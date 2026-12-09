#!/usr/bin/env python3
"""Deviation audit for RunLedger.

For every run in the ledger, against the protocol template:

- PARAM_OUT_OF_RANGE / PARAM_MISSING — recorded parameter outside its
  tolerance interval, or not recorded at all.
- STEP_MISSING / STEP_EXTRA — required step not done; step done that
  the protocol does not declare (required or optional).
- ARTIFACT_MISSING — required artifact absent from the run record.
- ARTIFACT_HASH_MISMATCH — artifact present but its recorded SHA-256
  differs from the protocol-declared expected hash (when declared),
  or a scanned file is not valid UTF-8 where the protocol requires
  text artifacts (ARTIFACT_NOT_UTF8).
- DURATION_ANOMALY — duration beyond median +/- 3.5 * MAD (robust;
  needs >=5 runs with durations).
- FILE_COUNT_OVER_LIMIT — scanned run exceeds protocol max_files.

Every run receives exactly one conclusion, never a pending bucket:
  reproducible                — no deviations at all
  reproducible_with_deviations— only non-critical deviations
  not_reproducible            — any critical deviation (critical param
                                out of range/missing, required step
                                missing, required artifact missing or
                                hash mismatch)

Comparability: runs are grouped by deviation signature (the set of
critical deviation codes) plus the binned values of comparability
keys (in-range vs the actual out-of-range value). Only runs in the
same group may be compared directly; the report states this per group.
"""

import statistics

from protocol import check_parameter

CRITICAL_CODES = {
    "PARAM_OUT_OF_RANGE_CRITICAL", "PARAM_MISSING_CRITICAL",
    "STEP_MISSING", "ARTIFACT_MISSING", "ARTIFACT_HASH_MISMATCH",
}


def _dev(code, detail, critical=False):
    return {"code": code, "detail": detail, "critical": critical}


def audit_run(run, proto, duration_stats=None):
    deviations = []
    params = run.get("parameters", {})
    for spec in proto.get("parameters", []):
        name = spec["name"]
        critical = bool(spec.get("critical"))
        value = params.get(name)
        ok, detail = check_parameter(spec, value if isinstance(value, (int, float)) else None)
        if not ok:
            if value is None:
                code = "PARAM_MISSING_CRITICAL" if critical else "PARAM_MISSING"
            else:
                code = "PARAM_OUT_OF_RANGE_CRITICAL" if critical else "PARAM_OUT_OF_RANGE"
            deviations.append(_dev(code, f"{name}: {detail}", critical))
    steps_done = set(run.get("steps_done", []))
    required = proto.get("required_steps", [])
    declared = set(required) | set(proto.get("optional_steps", []))
    if required or declared:
        for s in required:
            if s not in steps_done:
                deviations.append(_dev("STEP_MISSING", f"required step not done: {s}", True))
        for s in sorted(steps_done - declared):
            deviations.append(_dev("STEP_EXTRA", f"undeclared step done: {s}"))
    artifacts = run.get("artifacts", {})
    expected_hashes = proto.get("expected_hashes", {})
    require_utf8 = bool(proto.get("require_utf8_artifacts"))
    for name in proto.get("required_artifacts", []):
        if name not in artifacts:
            deviations.append(_dev("ARTIFACT_MISSING", f"required artifact absent: {name}", True))
        elif name in expected_hashes:
            got = artifacts[name].get("sha256") if isinstance(artifacts[name], dict) else None
            if got != expected_hashes[name]:
                deviations.append(_dev(
                    "ARTIFACT_HASH_MISMATCH",
                    f"{name}: sha256 {str(got)[:16]}... != expected {expected_hashes[name][:16]}...",
                    True))
    if require_utf8:
        for name, meta in sorted(artifacts.items()):
            if isinstance(meta, dict) and meta.get("utf8") is False:
                deviations.append(_dev("ARTIFACT_NOT_UTF8", f"artifact not valid UTF-8: {name}"))
    max_files = proto.get("max_files")
    n_files = params.get("n_files")
    if max_files is not None and isinstance(n_files, (int, float)) and n_files > max_files:
        deviations.append(_dev("FILE_COUNT_OVER_LIMIT",
                               f"n_files={n_files} > max_files={max_files}"))
    if duration_stats:
        field = proto.get("duration_field")
        dur = run.get(field) if field else None
        if isinstance(dur, (int, float)):
            med, mad = duration_stats
            if mad > 0 and abs(dur - med) > 3.5 * mad:
                deviations.append(_dev(
                    "DURATION_ANOMALY",
                    f"{field}={dur} vs median {med} (MAD {round(mad, 4)}, threshold 3.5*MAD)"))
    if any(d["critical"] for d in deviations):
        conclusion = "not_reproducible"
    elif deviations:
        conclusion = "reproducible_with_deviations"
    else:
        conclusion = "reproducible"
    return {"run_id": run["run_id"], "deviations": deviations, "conclusion": conclusion}


def duration_stats(runs, proto):
    field = proto.get("duration_field")
    if not field:
        return None
    vals = [r[field] for r in runs if isinstance(r.get(field), (int, float))]
    if len(vals) < 5:
        return None
    med = statistics.median(vals)
    mad = statistics.median([abs(v - med) for v in vals])
    return (med, mad)


def deviation_signature(audit_entry, run, proto):
    crit = sorted({d["code"] for d in audit_entry["deviations"] if d["critical"]})
    keys = []
    params = run.get("parameters", {})
    specs = {p["name"]: p for p in proto.get("parameters", [])}
    for key in proto.get("comparability_keys", []):
        spec = specs.get(key)
        value = params.get(key)
        if spec is None or not isinstance(value, (int, float)):
            keys.append(f"{key}=unrecorded")
        else:
            ok, _ = check_parameter(spec, value)
            keys.append(f"{key}=in_range" if ok else f"{key}={value}")
    return "crit[" + ",".join(crit) + "] " + " ".join(keys)


def audit_all(runs, proto):
    stats = duration_stats(runs, proto)
    audits = [audit_run(r, proto, stats) for r in runs]
    by_id = {r["run_id"]: r for r in runs}
    groups = {}
    for a in audits:
        sig = deviation_signature(a, by_id[a["run_id"]], proto)
        a["comparability_signature"] = sig
        groups.setdefault(sig, []).append(a["run_id"])
    group_list = [
        {"signature": sig, "run_ids": sorted(ids), "n": len(ids),
         "directly_comparable": True,
         "note": "runs in this group share critical-deviation status and "
                 "comparability-key bins; direct comparison is sound only within the group"}
        for sig, ids in sorted(groups.items())
    ]
    counts = {}
    for a in audits:
        counts[a["conclusion"]] = counts.get(a["conclusion"], 0) + 1
    code_counts = {}
    for a in audits:
        for d in a["deviations"]:
            code_counts[d["code"]] = code_counts.get(d["code"], 0) + 1
    return {
        "protocol_id": proto.get("protocol_id"),
        "n_runs": len(runs),
        "conclusion_counts": counts,
        "deviation_code_counts": dict(sorted(code_counts.items())),
        "duration_stats": ({"median": stats[0], "mad": stats[1]} if stats else None),
        "runs": audits,
        "comparability_groups": group_list,
    }


def result_stats(runs, audits, proto):
    """Result-field summary split by conclusion: shows whether
    not_reproducible runs would have distorted the headline number."""
    field = proto.get("result_field")
    if not field:
        return None
    concl = {a["run_id"]: a["conclusion"] for a in audits["runs"]}
    buckets = {}
    for r in runs:
        v = r.get(field)
        if isinstance(v, (int, float)):
            buckets.setdefault(concl.get(r["run_id"], "unknown"), []).append(v)
    out = {}
    for name, vals in sorted(buckets.items()):
        out[name] = {"n": len(vals), "mean": round(statistics.mean(vals), 6),
                     "min": min(vals), "max": max(vals)}
    clean = buckets.get("reproducible", []) + buckets.get("reproducible_with_deviations", [])
    all_vals = [v for vals in buckets.values() for v in vals]
    if clean and all_vals:
        out["headline"] = {
            "mean_all_runs": round(statistics.mean(all_vals), 6),
            "mean_reproducible_only": round(statistics.mean(clean), 6),
            "n_excluded_not_reproducible": len(buckets.get("not_reproducible", [])),
        }
    return out
