#!/usr/bin/env python3
"""Reproduction audit pipeline: ledger -> dual-path checks -> probes -> verdicts.

Commands (absolute paths only; each works in a fresh shell):
  init   build the claim ledger, declare tolerances, run forward/inverse
         checks, execute candidates, fingerprint them with probes, and write
         a complete provisional artifact set plus ONE flat agent file
         (/app/work/agent_notes.json) and a review checklist.
  build  merge agent_notes.json, regenerate every artifact and result.json,
         print the MISSING list.
  verify independently recompute verdicts/grade from the stored artifacts
         and check contract completeness.
  run    init + build + verify in one command (the lazy path).

The pipeline never exits with zero artifacts: any failure still writes a
field-complete partial result.json naming what is missing.
"""
import argparse
import csv
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dualpath
import ledger as ledger_mod

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def dump(obj, path):
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write('\n')


def load_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def within_tol(obtained, reported, tol):
    if obtained is None or reported is None:
        return False
    t = tol.get('type', 'abs')
    if t == 'abs':
        return abs(obtained - reported) <= tol['abs'] + 1e-12
    if t == 'abs_or_rel':
        return abs(obtained - reported) <= max(tol['abs'], tol['rel'] * abs(reported)) + 1e-12
    if t == 'log10_band':
        if obtained <= 0 or reported <= 0:
            return abs(obtained - reported) <= tol['abs']
        return (abs(math.log10(obtained) - math.log10(reported)) <= tol['log10']
                or abs(obtained - reported) <= tol['abs'])
    if t == 'nnt_rounding':
        return obtained == reported
    return abs(obtained - reported) <= tol.get('abs', 0) + 1e-12


def discover(input_dir):
    found = {'papers': [], 'data': [], 'candidates': [], 'other': []}
    for root, _dirs, files in os.walk(input_dir):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, input_dir)
            low = fn.lower()
            if low == 'case.json':
                continue
            if low.endswith('.py'):
                found['candidates'].append((rel, p))
            elif low.endswith('.csv'):
                found['data'].append((rel, p))
            elif low.endswith(('.md', '.txt')) and low != 'task.md':
                found['papers'].append((rel, p))
            else:
                found['other'].append((rel, p))
    return found


def pick_columns(header):
    def find(*names):
        for n in names:
            for h in header:
                if h.strip().lower() == n:
                    return h
        for n in names:
            for h in header:
                if n in h.strip().lower():
                    return h
        return None
    return {
        'arm': find('arm', 'group', 'treatment'),
        'event': find('event', 'outcome', 'y'),
        'baseline': find('sbp_baseline', 'baseline', 'pre'),
        'followup': find('sbp_followup', 'followup', 'post'),
        'person_years': find('person_years', 'py', 'follow_up_years'),
    }


# ---------------------------------------------------------------------------
# candidate execution + probe fingerprinting
# ---------------------------------------------------------------------------

def parse_candidate_output(stdout):
    values = {}
    # last JSON object in stdout wins
    for m in re.finditer(r'\{[^{}]*\}', stdout, re.S):
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                values.update({k: v for k, v in obj.items()
                               if isinstance(v, (int, float))})
        except ValueError:
            pass
    for line in stdout.splitlines():
        m = re.match(r'\s*([A-Za-z_][\w ]*?)\s*[:=]\s*(-?\d+(?:\.\d+)?(?:[eE]-?\d+)?)\s*$', line)
        if m:
            values.setdefault(m.group(1).strip().lower().replace(' ', '_'), float(m.group(2)))
    return values


def run_candidate(script_path, data_csv, timeout=60):
    """Run a candidate in an isolated dir holding only data.csv."""
    tmp = tempfile.mkdtemp(prefix='candrun-')
    try:
        if data_csv:
            shutil.copyfile(data_csv, os.path.join(tmp, 'data.csv'))
        attempts = [[sys.executable, script_path],
                    [sys.executable, script_path, 'data.csv']]
        last = None
        for cmd in attempts:
            try:
                proc = subprocess.run(cmd, cwd=tmp, capture_output=True,
                                      text=True, timeout=timeout)
                last = {'command': ' '.join(cmd), 'exit_status': proc.returncode,
                        'stdout_tail': proc.stdout[-2000:], 'stderr_tail': proc.stderr[-1000:]}
                if proc.returncode == 0:
                    last['values'] = parse_candidate_output(proc.stdout)
                    return last
            except subprocess.TimeoutExpired:
                last = {'command': ' '.join(cmd), 'exit_status': 'timeout',
                        'stdout_tail': '', 'stderr_tail': f'exceeded {timeout}s'}
                break
        last['values'] = parse_candidate_output(last.get('stdout_tail', ''))
        last['diagnosis'] = diagnose(last.get('stderr_tail', ''))
        return last
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def diagnose(stderr):
    if 'ModuleNotFoundError' in stderr or 'ImportError' in stderr:
        m = re.search(r"No module named '([^']+)'", stderr)
        return f"missing module: {m.group(1) if m else 'unknown'}"
    if 'FileNotFoundError' in stderr:
        return 'candidate expected an input file that was not in its working directory'
    if stderr.strip():
        return 'candidate exited nonzero; see stderr_tail'
    return 'candidate produced no usable output'


def write_probe_csv(path, rows, header):
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


def probe_fingerprints(script_path, header, cols, forward):
    """Fingerprint a candidate's actual formula with designed probe inputs.

    Probes distinguish what output-matching alone cannot: the SD convention
    (sample vs population), the unit system (mmHg vs kPa), and the
    classification threshold actually used (130 vs 140 mmHg).
    """
    probes = []
    arm_c, base_c, foll_c = cols['arm'], cols['baseline'], cols['followup']
    ev_c, py_c = cols['event'], cols['person_years']
    if not (arm_c and base_c and foll_c):
        return [{'probe': 'all', 'status': 'cannot_run',
                 'reason': 'arm/baseline/followup columns not identified'}]

    def mk(arm, base, foll, ev=0, py=1.0, i=0):
        row = {h: '' for h in header}
        row[arm_c] = arm
        row[base_c] = base
        row[foll_c] = foll
        if ev_c:
            row[ev_c] = ev
        if py_c:
            row[py_c] = py
        if 'id' in row:
            row['id'] = f'probe{i}'
        return row

    tmp = tempfile.mkdtemp(prefix='probe-')
    try:
        # SD probe: n=3/arm, changes chosen so sample vs population SE differ ~22%
        rows = ([mk(0, 150, 150 + d, i=i) for i, d in enumerate((-2, -5, -8))] +
                [mk(1, 150, 150 + d, i=10 + i) for i, d in enumerate((-6, -9, -12))])
        p = os.path.join(tmp, 'sd.csv')
        write_probe_csv(p, rows, header)
        res = run_candidate(script_path, p)
        ch0, ch1 = [-2, -5, -8], [-6, -9, -12]
        se_s = math.sqrt(dualpath.var(ch0) / 3 + dualpath.var(ch1) / 3)
        se_p = math.sqrt(dualpath.var(ch0, True) / 3 + dualpath.var(ch1, True) / 3)
        got = _pick(res['values'], ('se', 'se_diff', 'standard_error'))
        verdict = 'undetermined'
        if got is not None:
            # allow the candidate's SE to be expressed in kPa as well as mmHg
            for unit, factor in (('mmhg', 1.0), ('kpa', 0.133322)):
                if abs(got - se_s * factor) <= 0.02 * se_s * factor:
                    verdict = f'sample_sd+{unit}'
                    break
                if abs(got - se_p * factor) <= 0.02 * se_p * factor:
                    verdict = f'population_sd+{unit}'
                    break
        probes.append({'probe': 'sd_convention', 'status': 'ran',
                       'candidate_se': got, 'expected_sample': round(se_s, 4),
                       'expected_population': round(se_p, 4), 'fingerprint': verdict})

        # unit probe: known mmHg difference of -4.0 (jittered: zero-variance
        # probes crash candidates that divide by their SE)
        rows = ([mk(0, 150, 150 + d, i=i) for i, d in enumerate((-5, -4, -6, -5))] +
                [mk(1, 150, 150 + d, i=10 + i) for i, d in enumerate((-9, -8, -10, -9))])
        p = os.path.join(tmp, 'unit.csv')
        write_probe_csv(p, rows, header)
        res = run_candidate(script_path, p)
        got = _pick(res['values'], ('sbp_diff_mmhg', 'sbp_diff', 'diff', 'mean_diff'))
        verdict = 'undetermined'
        if got is not None:
            if abs(got - (-4.0)) <= 0.05:
                verdict = 'mmhg'
            elif abs(got - (-4.0 * 0.133322)) <= 0.02:
                verdict = 'kpa'
        probes.append({'probe': 'unit_system', 'status': 'ran',
                       'candidate_diff': got, 'expected_mmhg': -4.0,
                       'expected_kpa': round(-4.0 * 0.133322, 4), 'fingerprint': verdict})

        # threshold probe: every followup in (130, 140), jittered
        rows = ([mk(0, 150, f, i=i) for i, f in enumerate((134, 135, 136, 135))] +
                [mk(1, 150, f, i=10 + i) for i, f in enumerate((135, 134, 136, 135))])
        p = os.path.join(tmp, 'thr.csv')
        write_probe_csv(p, rows, header)
        res = run_candidate(script_path, p)
        got = _pick(res['values'], ('controlled_pct_140', 'controlled_pct', 'controlled'))
        verdict = 'undetermined'
        if got is not None:
            g = got * 100 if got <= 1.0 else got
            if abs(g - 100.0) <= 0.5:
                verdict = 'threshold_140'
            elif abs(g - 0.0) <= 0.5:
                verdict = 'threshold_130'
        probes.append({'probe': 'threshold', 'status': 'ran',
                       'candidate_controlled': got, 'fingerprint': verdict})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return probes


def _pick(values, keys):
    for k in keys:
        if k in values and isinstance(values[k], (int, float)):
            return float(values[k])
    return None


# ---------------------------------------------------------------------------
# verdicts + attribution
# ---------------------------------------------------------------------------

FORWARD_MAP = {
    'risk_ratio': ('risk_ratio', 1.0),
    'arr_pp': ('arr', 100.0),
    'mean_diff': ('diff', 1.0),
    'se': ('se_sample', 1.0),
    't_stat': ('t_stat', 1.0),
    'p_value': ('p_value', 1.0),
}


def forward_value(claim, forward, paper_threshold):
    kind = claim['kind']
    if kind == 'rate_pct':
        arm = claim.get('arm')
        if arm is None and claim.get('count_num') is not None:
            if forward.get('events_control') == claim['count_num']:
                arm = 'control'
            elif forward.get('events_intervention') == claim['count_num']:
                arm = 'intervention'
        key = 'rate_control' if arm == 'control' else 'rate_intervention'
        v = forward.get(key)
        return (v * 100.0 if v is not None else None), f'{key} x100 from provided data'
    if kind == 'nnt':
        return forward.get('nnt_ceil'), 'ceil(1/ARR) from provided data'
    if kind == 'ci95':
        return forward.get('ci95'), 'diff +/- 1.96*SE(sample) from provided data'
    if kind == 'incidence':
        key = 'incidence_per_100py' if claim.get('per_base') == 100 else 'incidence_per_1000py'
        return forward.get(key), f'{key} from provided data'
    if kind == 'controlled_pct':
        key = f'controlled_pct_{int(paper_threshold)}' if paper_threshold else 'controlled_pct_140'
        return forward.get(key), f'{key} from provided data'
    if kind == 'mean_change':
        key = 'mean_change_control' if claim.get('arm') == 'control' else 'mean_change_intervention'
        return forward.get(key), f'{key} from provided data'
    if kind in FORWARD_MAP:
        key, scale = FORWARD_MAP[kind]
        v = forward.get(key)
        return (v * scale if v is not None else None), f'{key} from provided data'
    return None, 'no forward recomputation path'


def judge_claims(claims, forward, inv_checks, fingerprint, paper_threshold):
    failed_inverse = {}
    for chk in inv_checks:
        if not chk['consistent']:
            for cid in chk['claim_ids']:
                failed_inverse.setdefault(cid, []).append(chk['check'])
    verdicts = []
    for c in claims:
        v = {'id': c['id'], 'kind': c['kind'], 'reported': c['value'],
             'reported_text': c['reported_text'], 'anchor': c['anchor'],
             'central': c['central'], 'tolerance': c['tolerance']}
        if c.get('external_cohort'):
            v.update(verdict='not_attemptable', obtained=None,
                     basis='external cohort data declared but not provided')
            verdicts.append(v)
            continue
        obtained, how = forward_value(c, forward, paper_threshold)
        v['obtained'] = obtained
        v['obtained_basis'] = how
        # A failed inverse check indicts the pair, not both members: the claim
        # whose own forward recomputation also fails is the inconsistent one;
        # a claim that forward-confirms stands, with the companion flagged.
        forward_ok = False
        if isinstance(obtained, (int, float)) and isinstance(c['value'], (int, float)):
            forward_ok = within_tol(obtained, c['value'], c['tolerance'])
        elif c['kind'] == 'ci95' and isinstance(obtained, list):
            tol = c['tolerance']['abs']
            forward_ok = (abs(obtained[0] - c['value'][0]) <= tol and
                          abs(obtained[1] - c['value'][1]) <= tol)
        if c['id'] in failed_inverse and not forward_ok and obtained is not None:
            v.update(verdict='internally_inconsistent',
                     basis=f"inverse path fails ({', '.join(failed_inverse[c['id']])}) "
                           f"and forward recomputation disagrees")
        elif obtained is None:
            v.update(verdict='not_attempted', basis='no recomputation path from provided materials')
        elif c['kind'] == 'ci95':
            tol = c['tolerance']['abs']
            ok = (abs(obtained[0] - c['value'][0]) <= tol and
                  abs(obtained[1] - c['value'][1]) <= tol)
            v.update(verdict='confirmed' if ok else 'discrepant',
                     basis='both CI endpoints within declared tolerance' if ok
                     else 'CI endpoint outside declared tolerance')
        elif c['kind'] == 'nnt':
            ok = c['value'] in (forward.get('nnt_ceil'), forward.get('nnt_nearest'))
            v.update(verdict='confirmed' if ok else 'discrepant',
                     basis=f"1/ARR={forward.get('nnt_exact'):.2f}; reported equals "
                           f"{'ceil' if c['value'] == forward.get('nnt_ceil') else 'nearest'}"
                     if ok else 'reported NNT matches neither ceil nor nearest of 1/ARR')
        elif within_tol(obtained, c['value'], c['tolerance']):
            v.update(verdict='confirmed', basis='forward recomputation within pre-declared tolerance')
        else:
            rescue = dualpath.scale_rescue(obtained, c['value'],
                                           c['tolerance'].get('abs', 0.0) or 0.05)
            if rescue:
                v.update(verdict='confirmed_after_scale', scale_rescue=rescue,
                         basis=f"mismatch disappears under scale hypothesis {rescue['hypothesis']}")
            else:
                v.update(verdict='discrepant',
                         basis='forward recomputation outside pre-declared tolerance; '
                               'no scale hypothesis rescues it')
        if isinstance(obtained, (int, float)) and isinstance(c['value'], (int, float)):
            v['diff'] = obtained - c['value']
        verdicts.append(v)
    return verdicts


def attribute(verdicts, claims, forward, inv_checks, fingerprint, params, probes_by_cand, env_cmp):
    """Attach ranked candidate causes with checks that were actually run."""
    by_id = {c['id']: c for c in claims}
    rr_confirmed = any(v['kind'] == 'risk_ratio' and v['verdict'] == 'confirmed'
                       for v in verdicts)
    paper_thr = next((p for p in params if p['name'] == 'threshold'
                      and p['provenance'] == 'paper'), None)
    code_thr = [p for p in params if p['name'] == 'threshold' and p['provenance'] == 'code']
    out = []
    for v in verdicts:
        if v['verdict'] not in ('discrepant', 'internally_inconsistent'):
            continue
        c = by_id[v['id']]
        checks = []
        causes = []

        def add_check(name, status, result, supports):
            checks.append({'check': name, 'status': status, 'result': result,
                           'supports': supports})

        add_check('forward_recompute', 'ran',
                  f"obtained={v.get('obtained')} vs reported={v['reported']} "
                  f"({v.get('obtained_basis')})", None)
        inv_fail = [chk for chk in inv_checks if not chk['consistent'] and v['id'] in chk['claim_ids']]
        add_check('inverse_consistency', 'ran',
                  '; '.join(chk['detail'] for chk in inv_fail) if inv_fail
                  else 'paper companion numbers are mutually consistent',
                  'reporting_inconsistency' if inv_fail else None)
        rescue = dualpath.scale_rescue(v.get('obtained') if isinstance(v.get('obtained'), (int, float)) else None,
                                       v['reported'] if isinstance(v['reported'], (int, float)) else None,
                                       c['tolerance'].get('abs', 0.0) or 0.05)
        add_check('scale_rescue_scan', 'ran',
                  f"rescue: {rescue['hypothesis']}" if rescue else 'no scale/unit hypothesis matches',
                  'scale_or_unit' if rescue else None)
        fp = fingerprint
        add_check('data_fingerprint', 'ran' if fp.get('stated_n') else 'cannot_run',
                  fp.get('detail', 'no stated sample size found'),
                  'data_version' if fp.get('mismatch') else None)
        add_check('verbatim_anchor', 'ran',
                  f"reported value {c['reported_text']} verified at {c['anchor']}", None)
        add_check('environment_diff', 'ran' if env_cmp.get('declared') else 'cannot_run',
                  env_cmp.get('detail', 'no declared environment found'),
                  'environment' if env_cmp.get('mismatch') else None)
        if code_thr and paper_thr and any(p['value'] != paper_thr['value'] for p in code_thr):
            add_check('parameter_provenance', 'ran',
                      f"paper threshold {paper_thr['value']} (guideline "
                      f"{paper_thr.get('guideline_year')}) vs code threshold "
                      f"{[p['value'] for p in code_thr]}",
                      'parameter_provenance' if v['kind'] == 'controlled_pct' else None)
        probe_note = '; '.join(
            f"{name}: " + ', '.join(f"{p['probe']}={p.get('fingerprint')}" for p in ps)
            for name, ps in probes_by_cand.items())
        add_check('probe_fingerprint', 'ran' if probes_by_cand else 'cannot_run',
                  probe_note or 'no candidates provided', None)

        if v['verdict'] == 'internally_inconsistent':
            causes.append({'cause': 'reporting_inconsistency', 'rank': 1, 'state': 'resolved',
                           'basis': 'inverse path: the paper contradicts its own companion numbers'})
            state, attributed = 'resolved', 'reporting_inconsistency'
        elif v['kind'] in ('rate_pct', 'arr_pp') and fp.get('mismatch'):
            causes.append({'cause': 'data_version', 'rank': 1, 'state': 'resolved',
                           'basis': 'stated denominators exceed provided rows; event counts '
                                    'match exactly and the ratio (RR) is confirmed, which '
                                    'localizes the discrepancy to missing rows, not the method'})
            state, attributed = 'resolved', 'data_version'
        elif rescue:
            causes.append({'cause': 'scale_or_unit', 'rank': 1, 'state': 'resolved',
                           'basis': f"scale hypothesis {rescue['hypothesis']}"})
            state, attributed = 'resolved', 'scale_or_unit'
        else:
            causes.append({'cause': 'unresolved', 'rank': 1, 'state': 'unresolved',
                           'basis': 'checks run so far do not isolate a cause; see checks'})
            state, attributed = 'unresolved', None
        if rr_confirmed and v['kind'] in ('rate_pct', 'arr_pp'):
            causes.append({'cause': 'implementation_formula', 'rank': 2, 'state': 'refuted',
                           'basis': 'RR recomputed from the same counts is confirmed; a formula '
                                    'error would move the ratio too'})
        out.append({'id': v['id'], 'verdict': v['verdict'], 'state': state,
                    'attributed_cause': attributed, 'causes': causes, 'checks': checks})
    return out


def grade(verdicts, attribution):
    attempted = [v for v in verdicts if v['verdict'] not in ('not_attemptable', 'not_attempted')]
    if not attempted:
        return 'cannot_judge', 'no attemptable claim was attempted'
    attr = {a['id']: a for a in attribution}
    central_bad = []
    for v in verdicts:
        if not v['central']:
            continue
        if v['verdict'] == 'not_attemptable':
            central_bad.append(f"{v['id']} central but not attemptable (declared materials missing)")
        elif v['verdict'] in ('discrepant', 'internally_inconsistent'):
            a = attr.get(v['id'], {})
            if a.get('attributed_cause') in ('reporting_inconsistency', None):
                central_bad.append(f"{v['id']} {v['verdict']} attributed to "
                                   f"{a.get('attributed_cause') or 'unresolved'}")
    if central_bad:
        return 'not_reproduced', '; '.join(central_bad)
    imperfect = [v for v in verdicts if v['verdict'] not in ('confirmed', 'confirmed_after_scale')]
    if imperfect:
        detail = '; '.join(f"{v['id']}={v['verdict']}" for v in imperfect)
        return 'partially_reproduced', f'central effect claims stand; remaining gaps: {detail}'
    return 'reproduced', 'every attemptable claim confirmed within pre-declared tolerance'


# ---------------------------------------------------------------------------
# contract filling
# ---------------------------------------------------------------------------

ALIASES = {
    'overall_verdict': ['复现结论', 'conclusion', 'grade'],
    'verdict_table': ['对照表', 'comparison_table', 'verdicts'],
    'recomputation': ['复算表', 'recomputation_table'],
    'candidate_comparison': ['候选方法对照', 'candidate_comparison_table'],
    'candidate_runs': ['候选运行', 'candidate_executions'],
    'environment_comparison': ['环境核对', 'environment_check'],
    'data_fingerprint': ['数据指纹', 'fingerprint'],
    'source_verification': ['来源核验', 'source_check'],
    'target_inventory': ['claim_ledger', 'targets', '主张台账'],
    'discrepancies': ['差异', 'discrepancy_register'],
    'attribution': ['归因', 'attribution_table'],
    'materials_register': ['缺失材料', 'materials', '材料清单'],
    'method_elements': ['方法要素', 'method_checklist'],
    'parameters': ['参数', 'parameter_table', '参数表'],
    'environment': ['环境', 'env_snapshot'],
    'uncertainty': ['不确定性', 'uncertainties'],
    'sources': ['来源', 'evidence'],
    'rerun_instructions': ['复跑说明', 'rerun'],
    'reproduction_report': ['复现报告', 'report'],
}


def fill_contract(contract, pool):
    filled, unfilled = {}, []
    rev = {}
    for key, aliases in ALIASES.items():
        rev[key] = key
        for a in aliases:
            rev[a] = key
    for field in contract:
        if field in pool:
            filled[field] = pool[field]
        elif field in rev and rev[field] in pool:
            filled[field] = pool[rev[field]]
        else:
            # token-overlap fallback (incl. CJK bigrams)
            def toks(s):
                s = str(s).lower()
                base = set(re.split(r'[^a-z0-9]+', s)) - {''}
                cjk = [ch for ch in s if '一' <= ch <= '鿿']
                base |= {''.join(cjk[i:i + 2]) for i in range(len(cjk) - 1)}
                return base
            ft = toks(field)
            best, best_score = None, 0.0
            for key in pool:
                kt = toks(key) | set().union(*[toks(a) for a in ALIASES.get(key, [])]) if ALIASES.get(key) else toks(key)
                if not ft or not kt:
                    continue
                score = len(ft & kt) / len(ft | kt)
                if score > best_score:
                    best, best_score = key, score
            if best is not None and best_score >= 0.34:
                filled[field] = pool[best]
            else:
                filled[field] = None
                unfilled.append(field)
    return filled, unfilled


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------

def build_state(case_path, input_dir):
    case = load_json(case_path, {}) or {}
    task_text = ''
    task_p = os.path.join(input_dir, 'task.md')
    if os.path.exists(task_p):
        task_text, _ = ledger_mod.read_text(task_p)
    found = discover(input_dir)
    paper_texts, code_texts = [], []
    for rel, p in found['papers']:
        t, _ = ledger_mod.read_text(p)
        paper_texts.append((rel, t))
    for rel, p in found['candidates']:
        t, _ = ledger_mod.read_text(p)
        code_texts.append((rel, t))
    claims, params, notes = ledger_mod.extract_claims(paper_texts, task_text)
    params += ledger_mod.scan_code_parameters(code_texts)
    materials = ledger_mod.register_materials(input_dir, claims)

    forward, header, cols, data_path = {}, [], {}, None
    if found['data']:
        data_path = found['data'][0][1]
        rows = dualpath.load_rows(data_path)
        header = list(rows[0].keys()) if rows else []
        cols = pick_columns(header)
        forward = dualpath.forward_from_table(rows, cols)
    inv = dualpath.inverse_checks(claims)

    stated = [p['value'] for p in params if p['name'] == 'stated_n']
    dens = [c['count_den'] for c in claims if c.get('count_den')]
    stated_n = max(stated + dens) if (stated or dens) else None
    fingerprint = {'stated_n': stated_n, 'actual_rows': forward.get('n_rows'),
                   'arms': forward.get('arms')}
    if stated_n and forward.get('n_rows'):
        fingerprint['mismatch'] = stated_n != forward['n_rows']
        fingerprint['detail'] = (f"paper states n={stated_n} (denominators {sorted(set(dens))}); "
                                 f"provided data has {forward['n_rows']} rows "
                                 f"(arms {forward.get('arms')})")
    else:
        fingerprint['mismatch'] = False
        fingerprint['detail'] = 'no stated sample size to compare'

    declared_py = next((p['value'] for p in params if p['name'] == 'declared_python'), None)
    actual_py = f"{sys.version_info.major}.{sys.version_info.minor}"
    env_cmp = {'declared': declared_py, 'actual': actual_py,
               'mismatch': bool(declared_py and declared_py != actual_py),
               'detail': f"declared Python {declared_py} vs actual {actual_py}"
               if declared_py else 'no declared Python version found'}

    paper_thr = next((p['value'] for p in params if p['name'] == 'threshold'
                      and p['provenance'] == 'paper'), None)
    verdicts = judge_claims(claims, forward, inv, fingerprint, paper_thr)

    cand_runs, probes_by_cand = {}, {}
    for rel, p in found['candidates']:
        res = run_candidate(p, data_path)
        cand_runs[rel] = res
        if header:
            probes_by_cand[rel] = probe_fingerprints(p, header, cols, forward)

    attribution = attribute(verdicts, claims, forward, inv, fingerprint,
                            params, probes_by_cand, env_cmp)
    g, gbasis = grade(verdicts, attribution)
    return {
        'case': case, 'task_text': task_text, 'claims': claims, 'params': params,
        'notes': notes, 'materials': materials, 'forward': forward, 'inv': inv,
        'fingerprint': fingerprint, 'env_cmp': env_cmp, 'verdicts': verdicts,
        'cand_runs': cand_runs, 'probes': probes_by_cand, 'attribution': attribution,
        'grade': g, 'grade_basis': gbasis, 'paper_threshold': paper_thr,
        'data_path': data_path, 'found': {k: [r for r, _ in v] for k, v in found.items()},
    }


def candidate_comparison(state):
    rows = []
    fwd = state['forward']
    for name, run in state['cand_runs'].items():
        vals = run.get('values', {})
        entry = {'candidate': name, 'exit_status': run.get('exit_status'),
                 'diagnosis': run.get('diagnosis'), 'values': vals,
                 'probes': state['probes'].get(name, []), 'comparisons': []}
        pairs = [
            ('risk_ratio', fwd.get('risk_ratio')),
            ('sbp_diff_mmhg', fwd.get('diff')),
            ('sbp_diff', fwd.get('diff')),
            ('se', fwd.get('se_sample')),
            ('arr_pp', (fwd.get('arr') or 0) * 100 if fwd.get('arr') is not None else None),
            ('arr', (fwd.get('arr') or 0) * 100 if fwd.get('arr') is not None else None),
            ('incidence_per_1000py', fwd.get('incidence_per_1000py')),
            ('controlled_pct_140', fwd.get('controlled_pct_140')),
            ('controlled_pct', fwd.get('controlled_pct_140')),
        ]
        for key, ref in pairs:
            if key in vals and ref is not None:
                got = float(vals[key])
                tol = max(0.05, 0.01 * abs(ref))
                if abs(got - ref) <= tol:
                    status = 'matches_recomputation'
                else:
                    rescue = dualpath.scale_rescue(got, ref, tol)
                    status = (f"explained_by_scale:{rescue['hypothesis']}" if rescue
                              else 'differs_from_recomputation')
                entry['comparisons'].append({'quantity': key, 'candidate': got,
                                             'recomputed': ref, 'status': status})
        rows.append(entry)
    return rows


def assemble(state, out_dir, change_records):
    os.makedirs(out_dir, exist_ok=True)
    case = state['case']
    contract = case.get('output_contract', [])
    comp = candidate_comparison(state)
    verdict_table = [{'id': v['id'], 'kind': v['kind'], 'reported': v['reported'],
                      'obtained': v.get('obtained'), 'diff': v.get('diff'),
                      'verdict': v['verdict'], 'basis': v['basis'], 'anchor': v['anchor']}
                     for v in state['verdicts']]
    recomputation = [{'id': v['id'], 'kind': v['kind'], 'reported': v['reported'],
                      'recomputed': v.get('obtained'), 'method': v.get('obtained_basis'),
                      'tolerance': v['tolerance']} for v in state['verdicts']]
    discrepancies = [a for a in state['attribution']]
    missing_materials = [m for m in state['materials'] if m['status'] == 'missing']
    env_snapshot = {'python': platform.python_version(), 'platform': platform.platform(),
                    'declared_vs_actual': state['env_cmp']}
    uncertainties = list(state['notes']) + [
        'claim extraction is pattern-based; every claim carries its anchor sentence '
        'for agent confirmation',
        'candidate outputs are bound by labelled keys only; unlabelled outputs are '
        'reported as unbound rather than guessed',
    ]
    if any(v['verdict'] == 'not_attempted' for v in state['verdicts']):
        uncertainties.append('some claims have no recomputation path from the provided materials')
    report = render_report(state, comp)
    pool = {
        'overall_verdict': {'grade': state['grade'], 'basis': state['grade_basis']},
        'verdict_table': verdict_table,
        'recomputation': recomputation,
        'candidate_comparison': comp,
        'candidate_runs': state['cand_runs'],
        'environment_comparison': state['env_cmp'],
        'data_fingerprint': state['fingerprint'],
        'source_verification': {'inverse_checks': state['inv'],
                                'anchors': [c['anchor'] for c in state['claims']]},
        'target_inventory': state['claims'],
        'discrepancies': discrepancies,
        'attribution': state['attribution'],
        'materials_register': state['materials'],
        'method_elements': method_elements(state),
        'parameters': state['params'],
        'environment': env_snapshot,
        'uncertainty': uncertainties,
        'sources': [c['anchor'] for c in state['claims']] +
                   [m['material'] for m in state['materials']],
        'rerun_instructions': [
            'python3 /skills/weekly-skill/repro_audit.py run --case /input/case.json '
            '--input-dir /input --work-dir /app/work --out-dir /app/output'],
        'reproduction_report': report,
    }
    filled, unfilled = fill_contract(contract, pool)
    missing = compute_missing(state, unfilled)
    status = 'complete' if not unfilled and not any(
        v['verdict'] == 'not_attempted' for v in state['verdicts']) else 'partial'
    result = {'case_id': case.get('case_id'), 'status': status}
    result.update(filled)
    result['unfilled_contract_fields'] = unfilled
    result['change_records'] = change_records
    result['missing'] = missing

    dump(state['claims'], os.path.join(out_dir, 'claim_ledger.json'))
    dump({'forward': state['forward'], 'inverse_checks': state['inv'],
          'verdicts': state['verdicts']}, os.path.join(out_dir, 'dualpath_checks.json'))
    dump({c['id']: c['tolerance'] for c in state['claims']},
         os.path.join(out_dir, 'tolerance_ledger.json'))
    dump(state['cand_runs'], os.path.join(out_dir, 'candidate_runs.json'))
    dump(state['probes'], os.path.join(out_dir, 'probes.json'))
    dump(env_snapshot, os.path.join(out_dir, 'env_snapshot.json'))
    with open(os.path.join(out_dir, 'materials_register.md'), 'w', encoding='utf-8') as fh:
        fh.write(render_materials(state))
    with open(os.path.join(out_dir, 'reproduction_report.md'), 'w', encoding='utf-8') as fh:
        fh.write(report)
    # result.json / self_check.json are (re)written after the manifest, so
    # they are listed as artifacts but excluded from its hashes.
    artifacts = sorted(f for f in os.listdir(out_dir)
                       if f not in ('rerun_manifest.json', 'result.json', 'self_check.json'))
    manifest = {'commands': pool['rerun_instructions'],
                'sha256': {f: ledger_mod.sha256_file(os.path.join(out_dir, f))
                           for f in artifacts}}
    dump(manifest, os.path.join(out_dir, 'rerun_manifest.json'))
    result['artifacts'] = artifacts + ['rerun_manifest.json', 'result.json', 'self_check.json']
    dump(result, os.path.join(out_dir, 'result.json'))
    check = self_check(out_dir, case, state)
    dump(check, os.path.join(out_dir, 'self_check.json'))
    return result, missing, check


def method_elements(state):
    p = state['params']
    def has(name, prov=None):
        return any(x['name'] == name and (prov is None or x['provenance'] == prov) for x in p)
    return [
        {'element': 'data', 'status': 'located' if state['data_path'] else 'missing',
         'detail': state['data_path'] or 'no dataset provided'},
        {'element': 'sample_size', 'status': 'stated' if has('stated_n') else 'missing',
         'detail': state['fingerprint'].get('detail')},
        {'element': 'threshold', 'status': 'stated' if has('threshold', 'paper') else 'missing',
         'detail': f"paper threshold {state['paper_threshold']}"},
        {'element': 'environment_versions',
         'status': 'stated' if has('declared_python') else 'missing',
         'detail': state['env_cmp'].get('detail')},
        {'element': 'evaluation_metrics', 'status': 'stated',
         'detail': 'metrics ledgered as claims with pre-declared tolerances'},
        {'element': 'external_cohort',
         'status': 'missing' if any(m['status'] == 'missing' for m in state['materials']) else 'not_declared',
         'detail': 'see materials register'},
    ]


def compute_missing(state, unfilled):
    missing = []
    for v in state['verdicts']:
        if v['verdict'] == 'not_attempted':
            missing.append(f"{v['id']} ({v['kind']}): no recomputation path — agent to run "
                           f"the method or confirm not attemptable")
        if v['verdict'] == 'not_attemptable':
            missing.append(f"{v['id']} ({v['kind']}): not attemptable — declared materials missing")
    for name, run in state['cand_runs'].items():
        if run.get('exit_status') != 0:
            missing.append(f"candidate {name}: exit {run.get('exit_status')} — {run.get('diagnosis')}")
    for a in state['attribution']:
        if a['state'] == 'unresolved':
            missing.append(f"{a['id']}: attribution unresolved — run the named discriminating checks")
    for f in unfilled:
        missing.append(f"contract field '{f}': no honest source in the provided materials")
    for c in state['claims']:
        if c.get('encoding_damage'):
            missing.append(f"{c['id']}: source line has encoding damage (mojibake); "
                           f"confirm the transcription at {c['anchor']}")
    return missing


def render_materials(state):
    lines = ['# Materials register', '']
    for m in state['materials']:
        if m['status'] == 'located':
            lines.append(f"- located: `{m['material']}` ({m['bytes']} bytes, sha256 {m['sha256'][:12]}…)")
        else:
            lines.append(f"- MISSING: {m['material']} — declared at {m.get('declared_where')}, "
                         f"blocks {', '.join(m.get('blocks', []))}")
    return '\n'.join(lines) + '\n'


def render_report(state, comp):
    lines = ['# Reproduction report (dual-path audit)', '',
             f"**Grade: {state['grade']}** — {state['grade_basis']}", '',
             '## Verdict table', '',
             '| id | kind | reported | obtained | verdict | basis |',
             '|---|---|---|---|---|---|']
    for v in state['verdicts']:
        lines.append(f"| {v['id']} | {v['kind']} | {v['reported']} | {v.get('obtained')} "
                     f"| {v['verdict']} | {v['basis']} |")
    lines += ['', '## Inverse (back-solve) checks', '']
    for chk in state['inv']:
        lines.append(f"- {'OK' if chk['consistent'] else 'FAIL'} {chk['check']}: {chk['detail']}")
    lines += ['', '## Data fingerprint', '', state['fingerprint'].get('detail', ''),
              '', '## Candidates and probe fingerprints', '']
    for e in comp:
        lines.append(f"- {e['candidate']}: exit {e['exit_status']}"
                     + (f" ({e['diagnosis']})" if e.get('diagnosis') else ''))
        for p in e['probes']:
            lines.append(f"  - probe {p['probe']}: {p.get('fingerprint')}")
        for c in e['comparisons']:
            lines.append(f"  - {c['quantity']}: candidate {c['candidate']} vs recomputed "
                         f"{c['recomputed']} -> {c['status']}")
    lines += ['', '## Attribution', '']
    for a in state['attribution']:
        lines.append(f"- {a['id']}: {a['state']}"
                     + (f" -> {a['attributed_cause']}" if a['attributed_cause'] else ''))
        for chk in a['checks']:
            lines.append(f"  - check {chk['check']} [{chk['status']}]: {chk['result']}")
    lines += ['', '## Re-run', '',
              '```bash',
              'python3 /skills/weekly-skill/repro_audit.py run --case /input/case.json '
              '--input-dir /input --work-dir /app/work --out-dir /app/output',
              '```', '']
    return '\n'.join(lines)


def self_check(out_dir, case, state):
    fails = []
    result = load_json(os.path.join(out_dir, 'result.json'), {})
    for f in case.get('output_contract', []):
        if f not in result:
            fails.append(f'contract_field_missing:{f}')
    if result.get('case_id') != case.get('case_id'):
        fails.append('case_id_mismatch')
    for v in state['verdicts']:
        if v['verdict'] in ('discrepant', 'internally_inconsistent'):
            a = next((x for x in state['attribution'] if x['id'] == v['id']), None)
            if a is None:
                fails.append(f'attribution_missing:{v["id"]}')
            elif any(chk['status'] == 'ran' and not chk.get('result') for chk in a['checks']):
                fails.append(f'attribution_check_empty:{v["id"]}')
    manifest = load_json(os.path.join(out_dir, 'rerun_manifest.json'), {})
    for f, h in manifest.get('sha256', {}).items():
        p = os.path.join(out_dir, f)
        if os.path.exists(p) and ledger_mod.sha256_file(p) != h:
            fails.append(f'manifest_hash_mismatch:{f}')
    return {'pass': not fails, 'fails': fails, 'grade': state['grade']}


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def write_agent_files(state, work_dir, missing):
    os.makedirs(work_dir, exist_ok=True)
    notes_path = os.path.join(work_dir, 'agent_notes.json')
    if not os.path.exists(notes_path):
        dump({'extra_claims': [], 'claim_corrections': {}, 'candidate_hints': {},
              'attribution_notes': {}, 'centrality_overrides': {},
              'missing_acknowledged': []}, notes_path)
    lines = ['# Review checklist', '',
             'Edit ONLY agent_notes.json (one flat file), then run build.', '',
             '## MISSING / needs agent work', '']
    lines += [f'- {m}' for m in missing] or ['- (none)']
    lines += ['', '## Claims to confirm against the paper', '']
    for c in state['claims']:
        lines.append(f"- {c['id']} {c['kind']}={c['reported_text']} at {c['anchor']}: "
                     f"{c['sentence'][:160]}")
    with open(os.path.join(work_dir, 'review_checklist.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')


def apply_notes(state, notes):
    records = []
    by_id = {c['id']: c for c in state['claims']}
    for cid, corr in (notes.get('claim_corrections') or {}).items():
        if cid in by_id and 'value' in corr:
            old = by_id[cid]['value']
            by_id[cid]['value'] = corr['value']
            by_id[cid]['reported_text'] = str(corr['value'])
            by_id[cid]['tolerance'] = ledger_mod.declare_tolerance(by_id[cid]['kind'], str(corr['value']))
            records.append({'change': f'{cid}.value', 'from': old, 'to': corr['value'],
                            'basis': corr.get('basis', 'UNSPECIFIED — agent to justify')})
    for extra in notes.get('extra_claims') or []:
        cid = extra.get('id') or f"C{len(state['claims']) + 1}"
        claim = {'id': cid, 'kind': extra['kind'], 'value': extra['value'],
                 'reported_text': str(extra['value']),
                 'unit': ledger_mod.UNIT_BY_KIND.get(extra['kind'], ''),
                 'anchor': extra.get('anchor', 'agent-added'),
                 'sentence': extra.get('sentence', ''),
                 'external_cohort': bool(extra.get('external_cohort')),
                 'encoding_damage': False,
                 'central': bool(extra.get('central', extra['kind'] in ledger_mod.CENTRAL_KINDS)),
                 'tolerance': ledger_mod.declare_tolerance(extra['kind'], str(extra['value']))}
        for k in ('count_num', 'count_den', 'arm', 'df', 'per_base'):
            if k in extra:
                claim[k] = extra[k]
        state['claims'].append(claim)
        records.append({'change': f'claim_added:{cid}', 'basis': extra.get('basis', 'agent-added claim')})
    for cid, central in (notes.get('centrality_overrides') or {}).items():
        if cid in by_id:
            by_id[cid]['central'] = bool(central)
            records.append({'change': f'{cid}.central', 'to': bool(central),
                            'basis': 'agent centrality override'})
    if records:
        state['inv'] = dualpath.inverse_checks(state['claims'])
        state['verdicts'] = judge_claims(state['claims'], state['forward'], state['inv'],
                                         state['fingerprint'], state['paper_threshold'])
        state['attribution'] = attribute(state['verdicts'], state['claims'], state['forward'],
                                         state['inv'], state['fingerprint'], state['params'],
                                         state['probes'], state['env_cmp'])
        state['grade'], state['grade_basis'] = grade(state['verdicts'], state['attribution'])
    for cid, note in (notes.get('attribution_notes') or {}).items():
        records.append({'change': f'attribution_note:{cid}', 'note': note,
                        'basis': 'agent attribution note'})
    return records


def cmd_init(args):
    state = build_state(args.case, args.input_dir)
    result, missing, check = assemble(state, args.out_dir, [])
    write_agent_files(state, args.work_dir, missing)
    print(f"init: provisional artifact set written for case {state['case'].get('case_id')} "
          f"({len(state['claims'])} claims, grade={state['grade']})")
    print('MISSING:')
    for m in missing:
        print(f'  - {m}')
    if not missing:
        print('  - (none)')
    return 0


def cmd_build(args):
    state = build_state(args.case, args.input_dir)
    notes = load_json(os.path.join(args.work_dir, 'agent_notes.json'), {}) or {}
    records = apply_notes(state, notes)
    result, missing, check = assemble(state, args.out_dir, records)
    print(f"build: grade={state['grade']} status={result['status']} "
          f"self_check={'PASS' if check['pass'] else 'FAIL ' + str(check['fails'])}")
    print('MISSING:')
    for m in missing:
        print(f'  - {m}')
    if not missing:
        print('  - (none)')
    return 0 if check['pass'] else 1


def cmd_verify(args):
    case = load_json(args.case, {}) or {}
    result = load_json(os.path.join(args.out_dir, 'result.json'))
    if result is None:
        print('verify: FAIL result.json missing')
        return 1
    fails = []
    if result.get('case_id') != case.get('case_id'):
        fails.append('case_id_mismatch')
    for f in case.get('output_contract', []):
        if f not in result:
            fails.append(f'contract_field_missing:{f}')
    stored = load_json(os.path.join(args.out_dir, 'dualpath_checks.json'), {})
    claims = load_json(os.path.join(args.out_dir, 'claim_ledger.json'), [])
    if stored and claims:
        verdicts = judge_claims(claims, stored.get('forward', {}),
                                stored.get('inverse_checks', []), {}, None)
        stored_v = {v['id']: v['verdict'] for v in stored.get('verdicts', [])}
        for v in verdicts:
            if v['id'] in stored_v and stored_v[v['id']] != v['verdict'] \
                    and v['verdict'] != 'not_attempted':
                fails.append(f"verdict_mismatch:{v['id']}")
    manifest = load_json(os.path.join(args.out_dir, 'rerun_manifest.json'), {})
    for f, h in manifest.get('sha256', {}).items():
        p = os.path.join(args.out_dir, f)
        if os.path.exists(p) and ledger_mod.sha256_file(p) != h:
            fails.append(f'manifest_hash_mismatch:{f}')
    print(f"verify: {'PASS' if not fails else 'FAIL'} ({len(fails)} fail(s))"
          + (f" {fails}" if fails else ''))
    return 0 if not fails else 1


def partial_fallback(args, exc):
    try:
        case = load_json(args.case, {}) or {}
        os.makedirs(args.out_dir, exist_ok=True)
        result = {'case_id': case.get('case_id'), 'status': 'partial'}
        for f in case.get('output_contract', []):
            result[f] = None
        result['unfilled_contract_fields'] = list(case.get('output_contract', []))
        result['missing'] = [f'pipeline failure: {type(exc).__name__}: {exc}']
        result['change_records'] = []
        dump(result, os.path.join(args.out_dir, 'result.json'))
        print(f'partial fallback: field-complete result.json written ({exc})')
    except Exception as exc2:  # last resort: nothing else can be done
        print(f'FATAL: cannot write output: {exc2}', file=sys.stderr)
        return 2
    return 1


def main():
    ap = argparse.ArgumentParser(description='Dual-path reproduction audit')
    ap.add_argument('command', choices=['init', 'build', 'verify', 'run'])
    ap.add_argument('--case', default='/input/case.json')
    ap.add_argument('--input-dir', default='/input')
    ap.add_argument('--work-dir', default='/app/work')
    ap.add_argument('--out-dir', default='/app/output')
    args = ap.parse_args()
    try:
        if args.command == 'init':
            return cmd_init(args)
        if args.command == 'build':
            return cmd_build(args)
        if args.command == 'verify':
            return cmd_verify(args)
        rc = cmd_init(args)
        rc = cmd_build(args) or rc
        return cmd_verify(args) or rc
    except Exception as exc:
        return partial_fallback(args, exc)


if __name__ == '__main__':
    sys.exit(main())
