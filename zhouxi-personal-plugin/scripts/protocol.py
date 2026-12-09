#!/usr/bin/env python3
"""Protocol template handling for RunLedger.

A protocol is a JSON object declaring what a correct run looks like:

{
  "protocol_id": "enzyme-assay-v2",
  "name": "Amylase activity assay",
  "parameters": [
    {"name": "temperature_c", "target": 37.0, "tolerance": 1.0, "unit": "C",
     "critical": true},
    {"name": "ph", "min": 6.8, "max": 7.2, "critical": true}
  ],
  "required_steps": ["prepare_buffer", "incubate", "measure"],
  "optional_steps": ["blank_control"],
  "required_artifacts": ["raw_readings.csv"],
  "comparability_keys": ["temperature_c", "ph"],
  "duration_field": "duration_min",
  "result_field": "activity_u_ml"
}

Parameter checks use target+-tolerance when target is given, else the
[min, max] interval. A parameter flagged critical makes any deviation
invalidate direct comparability; a non-critical deviation is recorded
but does not by itself break the comparability group.
"""

import json


def load_protocol(path):
    with open(path, encoding="utf-8") as f:
        proto = json.load(f)
    errors = validate_protocol(proto)
    if errors:
        raise ValueError("invalid protocol: " + "; ".join(errors))
    return proto


def validate_protocol(proto):
    errors = []
    if not isinstance(proto, dict):
        return ["protocol must be a JSON object"]
    if not proto.get("protocol_id"):
        errors.append("missing protocol_id")
    params = proto.get("parameters", [])
    if not isinstance(params, list):
        errors.append("parameters must be a list")
        params = []
    seen = set()
    for p in params:
        name = p.get("name")
        if not name:
            errors.append("parameter without name")
            continue
        if name in seen:
            errors.append(f"duplicate parameter name: {name}")
        seen.add(name)
        has_target = "target" in p and "tolerance" in p
        has_range = "min" in p and "max" in p
        if not (has_target or has_range):
            errors.append(f"parameter {name}: need target+tolerance or min+max")
        if has_range and p["min"] > p["max"]:
            errors.append(f"parameter {name}: min > max")
        if has_target and p["tolerance"] < 0:
            errors.append(f"parameter {name}: negative tolerance")
    for key in ("required_steps", "optional_steps", "required_artifacts",
                "comparability_keys"):
        v = proto.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            errors.append(f"{key} must be a list of strings")
    overlap = set(proto.get("required_steps", [])) & set(proto.get("optional_steps", []))
    if overlap:
        errors.append(f"steps both required and optional: {sorted(overlap)}")
    for key in proto.get("comparability_keys", []):
        if key not in seen:
            errors.append(f"comparability key not a declared parameter: {key}")
    return errors


def param_bounds(param):
    """Return (lo, hi) inclusive bounds for a parameter spec."""
    if "target" in param and "tolerance" in param:
        return param["target"] - param["tolerance"], param["target"] + param["tolerance"]
    return param["min"], param["max"]


def check_parameter(param, value):
    """Return (ok, detail). value None means not recorded."""
    lo, hi = param_bounds(param)
    if value is None:
        return False, f"not recorded (expected within [{lo}, {hi}])"
    if lo <= value <= hi:
        return True, f"{value} within [{lo}, {hi}]"
    return False, f"{value} outside [{lo}, {hi}]"
