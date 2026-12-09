#!/usr/bin/env python3
"""Candidate Y: variant implementation.

Differences vs the paper's stated method (planted for the audit to find):
reports SBP difference in kPa, ARR as a proportion, uses population SD for
the standard error, and applies the newer 130 mmHg control threshold.
"""
import csv
import json
import math
import statistics as st
import sys

THRESHOLD = 130
MMHG_TO_KPA = 0.133322


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'data.csv'
    rows = list(csv.DictReader(open(path, encoding='utf-8')))
    g0 = [r for r in rows if r['arm'] == '0']
    g1 = [r for r in rows if r['arm'] == '1']
    e0 = sum(int(r['event']) for r in g0)
    e1 = sum(int(r['event']) for r in g1)
    r0, r1 = e0 / len(g0), e1 / len(g1)
    ch0 = [float(r['sbp_followup']) - float(r['sbp_baseline']) for r in g0]
    ch1 = [float(r['sbp_followup']) - float(r['sbp_baseline']) for r in g1]
    diff = (st.mean(ch1) - st.mean(ch0)) * MMHG_TO_KPA
    se = math.sqrt(st.pvariance(ch0) / len(ch0) + st.pvariance(ch1) / len(ch1)) * MMHG_TO_KPA
    py = sum(float(r['person_years']) for r in rows)
    out = {
        'rate_control': round(r0, 4),
        'rate_intervention': round(r1, 4),
        'risk_ratio': round(r1 / r0, 4) if r0 else None,
        'arr': round(r0 - r1, 4),
        'nnt': round(1 / (r0 - r1), 4) if r0 > r1 else None,
        'sbp_diff': round(diff, 4),
        'se': round(se, 4),
        'incidence_per_1000py': round((e0 + e1) / py * 1000, 4),
        'controlled_pct': round(100 * sum(1 for r in g1 if float(r['sbp_followup']) < THRESHOLD) / len(g1), 4),
    }
    print(json.dumps(out))


if __name__ == '__main__':
    main()
