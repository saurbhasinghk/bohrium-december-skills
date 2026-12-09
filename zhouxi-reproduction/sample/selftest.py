#!/usr/bin/env python3
"""Truth-based self-test for the dual-path reproduction audit.

Runs the pipeline on the bundled sample case in a clean platform layout
(skill copied to an isolated weekly-skill dir, invoked by absolute path
from a foreign cwd) and asserts the planted ground truth:

  paper states n=480 (240/arm) but data.csv holds 462 rows (231/arm);
  rates/ARR discrepant -> data_version; RR/NNT/diff/CI/t/incidence/
  controlled confirmed; SE and p internally inconsistent (CI implies
  SE=0.867 not 0.61; t=-5.07 implies p~5e-7 not 0.004); external RR
  not_attemptable; candidate Y fingerprinted population_sd+kPa+threshold130
  with its diffs explained by scale hypotheses; grade partially_reproduced.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
FAILS = []


def check(name, cond, detail=''):
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {detail}' if detail and not cond else ''))
    if not cond:
        FAILS.append(name)


def load(p):
    with open(p, encoding='utf-8') as fh:
        return json.load(fh)


def run_pipeline(workroot, notes=None):
    skill_dir = os.path.join(workroot, 'weekly-skill')
    os.makedirs(skill_dir, exist_ok=True)
    for f in ('repro_audit.py', 'ledger.py', 'dualpath.py'):
        shutil.copyfile(os.path.join(SKILL, f), os.path.join(skill_dir, f))
    inp = os.path.join(workroot, 'input')
    shutil.copytree(HERE, inp, ignore=shutil.ignore_patterns('selftest.py'))
    work = os.path.join(workroot, 'work')
    out = os.path.join(workroot, 'output')
    script = os.path.join(skill_dir, 'repro_audit.py')
    base = ['--case', os.path.join(inp, 'case.json'), '--input-dir', inp,
            '--work-dir', work, '--out-dir', out]
    r = subprocess.run([sys.executable, script, 'init'] + base,
                       cwd=workroot, capture_output=True, text=True)
    if notes is not None:
        with open(os.path.join(work, 'agent_notes.json'), 'w', encoding='utf-8') as fh:
            json.dump(notes, fh)
    r2 = subprocess.run([sys.executable, script, 'build'] + base,
                        cwd=workroot, capture_output=True, text=True)
    r3 = subprocess.run([sys.executable, script, 'verify'] + base,
                        cwd=workroot, capture_output=True, text=True)
    return out, r, r2, r3


def main():
    tmp = tempfile.mkdtemp(prefix='zr-selftest-')
    out, r_init, r_build, r_verify = run_pipeline(os.path.join(tmp, 'case1'))
    check('init exit 0', r_init.returncode == 0, r_init.stderr[-500:])
    check('build exit 0', r_build.returncode == 0, r_build.stdout[-500:] + r_build.stderr[-500:])
    check('verify PASS', r_verify.returncode == 0 and 'PASS' in r_verify.stdout, r_verify.stdout)

    result = load(os.path.join(out, 'result.json'))
    claims = load(os.path.join(out, 'claim_ledger.json'))
    checks_doc = load(os.path.join(out, 'dualpath_checks.json'))
    verdicts = {v['id']: v for v in checks_doc['verdicts']}
    by_kind = {}
    for v in checks_doc['verdicts']:
        by_kind.setdefault(v['kind'], []).append(v)

    check('case_id preserved', result['case_id'] == 'SELFTEST-ZR-001')
    check('claims mined >= 13', len(claims) >= 13, f"got {len(claims)}")
    check('all claims anchored in paper.md',
          all(c['anchor'].startswith('paper.md') for c in claims))
    check('mojibake claim flagged',
          any(c['encoding_damage'] for c in claims))

    def verdict_of(kind, value=None):
        vs = by_kind.get(kind, [])
        if value is not None:
            vs = [v for v in vs if v['reported'] == value]
        return vs[0]['verdict'] if vs else None

    check('control rate discrepant', verdict_of('rate_pct', 12.9) == 'discrepant')
    check('intervention rate discrepant', verdict_of('rate_pct', 7.9) == 'discrepant')
    check('RR confirmed', verdict_of('risk_ratio', 0.61) == 'confirmed')
    check('external RR not_attemptable', verdict_of('risk_ratio', 0.68) == 'not_attemptable')
    check('ARR discrepant', verdict_of('arr_pp') == 'discrepant')
    check('NNT confirmed', verdict_of('nnt') == 'confirmed')
    check('diff confirmed', verdict_of('mean_diff') == 'confirmed')
    check('CI confirmed', verdict_of('ci95') == 'confirmed')
    check('SE internally_inconsistent', verdict_of('se') == 'internally_inconsistent')
    check('t confirmed', verdict_of('t_stat') == 'confirmed')
    check('p internally_inconsistent', verdict_of('p_value') == 'internally_inconsistent')
    check('incidence confirmed', verdict_of('incidence') == 'confirmed')
    check('controlled confirmed', all(v['verdict'] == 'confirmed' for v in by_kind.get('controlled_pct', [])))
    check('mean changes confirmed', all(v['verdict'] == 'confirmed' for v in by_kind.get('mean_change', [])))

    inv = {c['check']: c for c in checks_doc['inverse_checks']}
    check('inverse CI->SE fails', inv['ci_width_implies_se']['consistent'] is False)
    check('inverse t->p fails', inv['t_implies_p']['consistent'] is False)
    check('inverse rates->RR holds', inv['rates_imply_rr']['consistent'] is True)
    check('inverse pct*n holds', all(c['consistent'] for c in checks_doc['inverse_checks']
                                     if c['check'] == 'pct_times_n_is_count'))

    check('grade partially_reproduced',
          result['overall_verdict']['grade'] == 'partially_reproduced',
          str(result.get('overall_verdict')))
    check('fingerprint mismatch recorded',
          result['data_fingerprint']['mismatch'] is True and
          result['data_fingerprint']['stated_n'] == 480 and
          result['data_fingerprint']['actual_rows'] == 462)
    check('env mismatch recorded', result['environment_comparison']['mismatch'] is True)

    attr = {a['id']: a for a in result['attribution']}
    rate_ids = [v['id'] for v in by_kind['rate_pct']]
    check('rates attributed data_version',
          all(attr[i]['attributed_cause'] == 'data_version' for i in rate_ids))
    se_id = by_kind['se'][0]['id']
    check('SE attributed reporting_inconsistency',
          attr[se_id]['attributed_cause'] == 'reporting_inconsistency')
    check('every attribution check ran or named cannot_run',
          all(chk['status'] in ('ran', 'cannot_run') and chk['result']
              for a in result['attribution'] for chk in a['checks']))

    comp = {e['candidate']: e for e in result['candidate_comparison']}
    x = comp['candidate_x.py']
    y = comp['candidate_y.py']
    check('candidate X all match recomputation',
          all(c['status'] == 'matches_recomputation' for c in x['comparisons']),
          str(x['comparisons']))
    ystat = {c['quantity']: c['status'] for c in y['comparisons']}
    check('candidate Y diff explained by kPa scale',
          ystat.get('sbp_diff', '').startswith('explained_by_scale'), str(ystat))
    check('candidate Y ARR explained by percent scale',
          ystat.get('arr', '').startswith('explained_by_scale'), str(ystat))
    check('candidate Y controlled differs (threshold)',
          ystat.get('controlled_pct') == 'differs_from_recomputation', str(ystat))
    yprobes = {p['probe']: p.get('fingerprint') for p in y['probes']}
    xprobes = {p['probe']: p.get('fingerprint') for p in x['probes']}
    check('probe X: sample_sd+mmhg', xprobes.get('sd_convention') == 'sample_sd+mmhg', str(xprobes))
    check('probe X: threshold_140', xprobes.get('threshold') == 'threshold_140', str(xprobes))
    check('probe Y: population_sd+kpa', yprobes.get('sd_convention') == 'population_sd+kpa', str(yprobes))
    check('probe Y: kpa', yprobes.get('unit_system') == 'kpa', str(yprobes))
    check('probe Y: threshold_130', yprobes.get('threshold') == 'threshold_130', str(yprobes))

    check('sponsor_notes honestly unfilled',
          result['sponsor_notes'] is None and 'sponsor_notes' in result['unfilled_contract_fields'])
    check('Chinese contract fields filled',
          result['复现结论'] is not None and result['对照表'] is not None and
          result['归因'] is not None and result['复算表'] is not None)
    check('status partial (unfilled field)', result['status'] == 'partial')
    check('MISSING printed by build', 'MISSING:' in r_build.stdout)

    # determinism: second clean run, identical verdict summary
    out2, _, _, _ = run_pipeline(os.path.join(tmp, 'case2'))
    v2 = load(os.path.join(out2, 'dualpath_checks.json'))['verdicts']
    s1 = sorted((v['id'], v['verdict']) for v in checks_doc['verdicts'])
    s2 = sorted((v['id'], v['verdict']) for v in v2)
    check('determinism: identical verdicts across runs', s1 == s2)

    # overrides path: correct the planted SE -> verdict flips, change recorded
    notes = {'claim_corrections': {se_id: {'value': 0.87,
             'basis': 'erratum: SE corrected to match CI'}}}
    out3, _, r3b, r3v = run_pipeline(os.path.join(tmp, 'case3'), notes=notes)
    res3 = load(os.path.join(out3, 'result.json'))
    v3 = {v['id']: v for v in load(os.path.join(out3, 'dualpath_checks.json'))['verdicts']}
    check('override: SE confirmed after correction', v3[se_id]['verdict'] == 'confirmed',
          str(v3[se_id]))
    check('override: change_records recorded',
          any('value' in str(cr.get('change', '')) for cr in res3['change_records']))
    check('override: verify PASS', r3v.returncode == 0, r3v.stdout)

    # degraded input: empty input dir still yields a field-complete partial set
    empty = os.path.join(tmp, 'empty')
    os.makedirs(os.path.join(empty, 'input'))
    with open(os.path.join(empty, 'input', 'case.json'), 'w', encoding='utf-8') as fh:
        json.dump({'case_id': 'EMPTY-1', 'output_contract': ['overall_verdict', 'sponsor_notes']}, fh)
    skill_dir = os.path.join(empty, 'weekly-skill')
    os.makedirs(skill_dir)
    for f in ('repro_audit.py', 'ledger.py', 'dualpath.py'):
        shutil.copyfile(os.path.join(SKILL, f), os.path.join(skill_dir, f))
    r = subprocess.run([sys.executable, os.path.join(skill_dir, 'repro_audit.py'), 'run',
                        '--case', os.path.join(empty, 'input', 'case.json'),
                        '--input-dir', os.path.join(empty, 'input'),
                        '--work-dir', os.path.join(empty, 'work'),
                        '--out-dir', os.path.join(empty, 'output')],
                       capture_output=True, text=True)
    res_e = load(os.path.join(empty, 'output', 'result.json'))
    check('empty input: partial set exists with case_id',
          res_e['case_id'] == 'EMPTY-1' and 'overall_verdict' in res_e)
    check('empty input: grade cannot_judge',
          res_e['overall_verdict']['grade'] == 'cannot_judge', str(res_e.get('overall_verdict')))

    print(f"\n{len(FAILS)} failure(s)" if FAILS else '\nALL PASS')
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main())
