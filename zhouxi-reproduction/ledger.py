"""Claim ledger: turn provided materials into an auditable claim inventory.

The ledger is the spine of this skill.  Every numeric assertion the paper
makes becomes one ledger row carrying: the value exactly as printed, a
file:line anchor with the full sentence, a unit tag, a centrality flag, a
tolerance declared BEFORE any verdict is computed, and provenance notes
(including encoding damage when the source text is mojibake).  Parameters
are ledgered separately with provenance (paper statement vs code default vs
reproducer choice) and guideline-year context when the paper states one, so
a candidate silently using a newer guideline threshold is visible as a
provenance conflict rather than a mystery mismatch.

Materials are registered with SHA-256; materials the paper declares but the
case does not provide (e.g. an external validation cohort) are registered
as missing with the claims they block.

Stdlib only.  Deterministic.
"""
import hashlib
import os
import re

MOJIBAKE_RE = re.compile(r'(Ã[\x80-\xbf]|å[\x80-\xbf]|æ[\x80-\xbf]|ç[\x80-\xbf]|ï¿½|�)')


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def read_text(path):
    with open(path, 'rb') as fh:
        raw = fh.read()
    try:
        return raw.decode('utf-8'), False
    except UnicodeDecodeError:
        return raw.decode('utf-8', errors='replace'), True


def logical_lines(text):
    """Join wrapped lines; keep the starting physical line number as anchor."""
    out = []
    buf, start = '', 1
    for i, line in enumerate(text.splitlines(), 1):
        if not buf:
            start = i
        buf = (buf + ' ' + line.strip()).strip() if buf else line.strip()
        if line.strip() == '' or buf.endswith(('.', ':', ';', '|')) or len(buf) > 400:
            if buf:
                out.append((start, buf))
            buf = ''
    if buf:
        out.append((start, buf))
    return out


def sentences(line):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', line) if s.strip()]


NUM = r'-?\d+(?:\.\d+)?'

CLAIM_PATTERNS = [
    # (kind, regex with named groups, builder name)
    ('rate_pct', re.compile(
        r'(?P<arm>control|intervention|treatment|placebo)[^.]{0,60}?'
        r'(?P<val>' + NUM + r')\s*%\s*\(\s*(?P<num>\d+)\s*/\s*(?P<den>\d+)\s*\)', re.I)),
    ('rate_pct', re.compile(
        r'(?P<val>' + NUM + r')\s*%\s*\(\s*(?P<num>\d+)\s*/\s*(?P<den>\d+)\s*\)')),
    ('risk_ratio', re.compile(
        r'\b(?:risk ratio|relative risk|RR)\b[^.]{0,30}?(?P<val>' + NUM + r')', re.I)),
    ('arr_pp', re.compile(
        r'\b(?:absolute risk reduction|ARR)\b[^.]{0,40}?(?P<val>' + NUM + r')\s*(?:percentage points|pp|%)', re.I)),
    ('nnt', re.compile(
        r'\b(?:number needed to treat|NNT)\b[^.]{0,30}?(?P<val>\d+)', re.I)),
    ('mean_diff', re.compile(
        r'\b(?:mean difference|difference in mean|between-group difference)\b[^.=]{0,60}?'
        r'(?<!\()(?P<val>-?\d+\.\d+)\s*(?P<unit>mmHg|kPa|mg/dL|mmol/L)?', re.I)),
    ('ci95', re.compile(
        r'95%\s*(?:CI|confidence interval)[^.]{0,20}?\[?\s*(?P<lo>' + NUM + r')\s*(?:,|to)\s*(?P<hi>' + NUM + r')\s*\]?', re.I)),
    ('se', re.compile(r'\bSE\b\s*(?:of|=)?\s*(?P<val>' + NUM + r')')),
    ('t_stat', re.compile(r'\bt\(\s*(?P<df>\d+)\s*\)\s*=\s*(?P<val>' + NUM + r')')),
    ('p_value', re.compile(r'\bp\s*=\s*(?P<val>0?\.\d+)')),
    ('incidence', re.compile(
        r'(?P<val>' + NUM + r')\s*per\s*(?P<base>100|1000)\s*person-years', re.I)),
    ('controlled_pct', re.compile(
        r'\bcontrolled\b[^.]{0,60}?(?P<val>' + NUM + r')\s*%', re.I)),
    ('controlled_pct', re.compile(
        r'(?P<val>' + NUM + r')\s*%[^.]{0,40}?\bcontrolled\b', re.I)),
    ('mean_change', re.compile(
        r'(?P<arm>control|intervention|treatment|placebo)[^.]{0,40}?'
        r'mean (?:change|reduction)[^.]{0,30}?(?P<val>' + NUM + r')', re.I)),
]

UNIT_BY_KIND = {
    'rate_pct': 'percent', 'arr_pp': 'percentage_points', 'risk_ratio': 'ratio',
    'nnt': 'persons', 'mean_diff': 'mmHg', 'ci95': 'mmHg', 'se': 'mmHg',
    't_stat': 'dimensionless', 'p_value': 'probability',
    'incidence': 'per_person_years', 'controlled_pct': 'percent',
    'mean_change': 'mmHg',
}

CENTRAL_KINDS = {'rate_pct', 'risk_ratio', 'arr_pp', 'mean_diff', 'controlled_pct'}


def declare_tolerance(kind, reported_text):
    """Tolerance declared before judging: half a rounding unit, with
    kind-specific floors recorded in the tolerance ledger."""
    t = str(reported_text).strip().rstrip('%')
    dec = len(t.split('.')[1]) if '.' in t else 0
    half = 0.5 * 10 ** (-dec)
    if kind == 'nnt':
        return {'type': 'nnt_rounding', 'abs': 0.0,
                'basis': 'NNT accepted if it equals ceil or nearest of 1/ARR'}
    if kind == 'p_value':
        return {'type': 'log10_band', 'abs': 0.001, 'log10': 0.5,
                'basis': 'p-values judged on order of magnitude plus abs floor'}
    if kind == 'ci95':
        return {'type': 'endpoint_abs', 'abs': max(half, 0.15),
                'basis': 'CI endpoints: half rounding unit, floor 0.15'}
    if kind in ('risk_ratio',):
        return {'type': 'abs_or_rel', 'abs': max(half, 0.005), 'rel': 0.01,
                'basis': 'ratio: half rounding unit or 1% relative, larger wins'}
    return {'type': 'abs', 'abs': half,
            'basis': 'half a rounding unit of the printed precision'}


def extract_claims(texts, task_text=''):
    """texts: list of (filename, text). Returns (claims, parameters, notes)."""
    claims, parameters, notes = [], [], []
    seen = set()
    task_lower = task_text.lower()
    for fname, text in texts:
        for lineno, line in logical_lines(text):
            damaged = bool(MOJIBAKE_RE.search(line))
            for sent in sentences(line):
                external = bool(re.search(r'external|validation cohort|held-out', sent, re.I))
                for kind, pat in CLAIM_PATTERNS:
                    for m in pat.finditer(sent):
                        g = m.groupdict()
                        key = (kind, g.get('val'), fname, lineno)
                        if key in seen:
                            continue
                        seen.add(key)
                        cid = f"C{len(claims) + 1}"
                        if kind == 'ci95':
                            value = [float(g['lo']), float(g['hi'])]
                            reported_text = f"[{g['lo']}, {g['hi']}]"
                        else:
                            value = float(g['val'])
                            reported_text = g['val']
                        claim = {
                            'id': cid, 'kind': kind, 'value': value,
                            'reported_text': reported_text,
                            'unit': (g.get('unit') or UNIT_BY_KIND.get(kind, '')),
                            'anchor': f"{fname}:L{lineno}", 'sentence': sent[:400],
                            'external_cohort': external,
                            'encoding_damage': damaged,
                            'central': kind in CENTRAL_KINDS and not external,
                            'tolerance': declare_tolerance(kind, reported_text),
                        }
                        if g.get('num'):
                            claim['count_num'] = int(g['num'])
                            claim['count_den'] = int(g['den'])
                        if g.get('arm'):
                            claim['arm'] = 'control' if g['arm'].lower() in ('control', 'placebo') else 'intervention'
                        if g.get('df'):
                            claim['df'] = int(g['df'])
                        if g.get('base'):
                            claim['per_base'] = int(g['base'])
                        if external and 'external' in task_lower:
                            claim['central'] = True
                        claims.append(claim)
                # parameters with provenance
                for pm in re.finditer(
                        r'(?:threshold|cut-?off)[^.]{0,40}?(\d+(?:\.\d+)?)\s*(mmHg|kPa|mg/dL|mmol/L)?'
                        r'(?:[^.]{0,40}?\b(19|20)\d{2}\b[^.]{0,20}?guideline)?', sent, re.I):
                    year = re.search(r'\b((?:19|20)\d{2})\b[^.]{0,20}?guideline', sent, re.I)
                    parameters.append({
                        'name': 'threshold', 'value': float(pm.group(1)),
                        'unit': pm.group(2) or 'mmHg', 'provenance': 'paper',
                        'guideline_year': int(year.group(1)) if year else None,
                        'anchor': f"{fname}:L{lineno}", 'sentence': sent[:300]})
                for nm in re.finditer(r'\bn\s*=\s*(\d+)|(\d+)\s+participants|(\d+)\s+per arm', sent, re.I):
                    val = next(x for x in nm.groups() if x)
                    parameters.append({
                        'name': 'stated_n', 'value': int(val), 'unit': 'persons',
                        'provenance': 'paper', 'anchor': f"{fname}:L{lineno}",
                        'sentence': sent[:300]})
                for vm in re.finditer(r'Python\s+(\d+\.\d+)', sent):
                    parameters.append({
                        'name': 'declared_python', 'value': vm.group(1),
                        'unit': 'version', 'provenance': 'paper',
                        'anchor': f"{fname}:L{lineno}", 'sentence': sent[:300]})
    if any(c['encoding_damage'] for c in claims):
        notes.append('encoding damage (mojibake) detected on at least one claim line; '
                     'numbers still extracted, provenance marked degraded')
    return claims, parameters, notes


def scan_code_parameters(code_texts):
    """Parameters asserted by candidate code (provenance: code)."""
    params = []
    for fname, text in code_texts:
        for m in re.finditer(r'(?:THRESHOLD|threshold|CUTOFF|cutoff)\s*=\s*(\d+(?:\.\d+)?)', text):
            params.append({'name': 'threshold', 'value': float(m.group(1)),
                           'unit': 'mmHg', 'provenance': 'code', 'source': fname})
        if re.search(r'0\.133322|0\.1333|kPa', text):
            params.append({'name': 'unit_conversion', 'value': 'mmHg->kPa x0.133322',
                           'unit': 'kPa', 'provenance': 'code', 'source': fname})
        if re.search(r'pstdev|population', text):
            params.append({'name': 'sd_convention', 'value': 'population',
                           'unit': '', 'provenance': 'code', 'source': fname})
    return params


def register_materials(input_dir, claims):
    materials = []
    for root, _dirs, files in os.walk(input_dir):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, input_dir)
            materials.append({'material': rel, 'status': 'located',
                              'sha256': sha256_file(p), 'bytes': os.path.getsize(p)})
    external = [c for c in claims if c.get('external_cohort')]
    if external:
        materials.append({
            'material': 'external validation cohort data', 'status': 'missing',
            'declared_where': external[0]['anchor'],
            'blocks': [c['id'] for c in external],
            'note': 'declared in the paper but not provided in the case materials'})
    return materials
