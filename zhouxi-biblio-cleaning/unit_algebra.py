"""Compositional unit algebra for literature-extraction cleaning.

Instead of a lookup table of whole unit strings, a unit expression is
*parsed*: split into numerator/denominator factors, each factor an atom
raised to an integer exponent.  Every atom carries a dimension vector
over base dimensions (mass, length, time, amount, pressure, activity,
count) and a scale factor to the base unit of its dimension.  The
composed expression therefore has a dimension vector and a total scale,
so compound units never seen before (``mg·m^-2·d^-1``, ``mmol·L^-1``,
``kg/m2``) convert correctly without a table entry, and cross-dimension
conversions are refused by construction (dimension vectors differ).

Two bridges cross dimensions only with extra evidence:
  * mass concentration <-> amount concentration needs the substance's
    molar mass (explicit table; unknown substance -> no bridge, the
    record is concluded KEEP_WITH_FLAGS by the caller, never guessed);
  * HbA1c NGSP % <-> IFCC mmol/mol is an affine relation, applied only
    when the indicator is HbA1c.

Stdlib only.  Deterministic.
"""

import re

# Base dimension order for vectors.
DIMS = ("mass", "length", "time", "amount", "pressure", "activity", "count")
ZERO = (0,) * len(DIMS)


def _vec(**kw):
    v = [0] * len(DIMS)
    for k, n in kw.items():
        v[DIMS.index(k)] = n
    return tuple(v)


# atom -> (dimension vector, scale to base unit of that dimension)
# Base units: g, m, s, mol, Pa, IU(activity), count.  Volume is length^3
# expressed through litre atoms (1 L = 1e-3 m^3) so concentration
# composes as mass * length^-3 naturally.
ATOMS = {
    # mass (base g)
    "g": (_vec(mass=1), 1.0), "kg": (_vec(mass=1), 1e3),
    "mg": (_vec(mass=1), 1e-3), "µg": (_vec(mass=1), 1e-6),
    "ug": (_vec(mass=1), 1e-6), "mcg": (_vec(mass=1), 1e-6),
    "ng": (_vec(mass=1), 1e-9), "t": (_vec(mass=1), 1e6),
    # length (base m)
    "m": (_vec(length=1), 1.0), "cm": (_vec(length=1), 1e-2),
    "mm": (_vec(length=1), 1e-3), "km": (_vec(length=1), 1e3),
    "µm": (_vec(length=1), 1e-6), "um": (_vec(length=1), 1e-6),
    "nm": (_vec(length=1), 1e-9),
    # volume as length^3 (base m^3)
    "l": (_vec(length=3), 1e-3), "ml": (_vec(length=3), 1e-6),
    "dl": (_vec(length=3), 1e-4), "µl": (_vec(length=3), 1e-9),
    "ul": (_vec(length=3), 1e-9),
    # time (base s)
    "s": (_vec(time=1), 1.0), "min": (_vec(time=1), 60.0),
    "h": (_vec(time=1), 3600.0), "hr": (_vec(time=1), 3600.0),
    "d": (_vec(time=1), 86400.0), "day": (_vec(time=1), 86400.0),
    "days": (_vec(time=1), 86400.0), "wk": (_vec(time=1), 604800.0),
    "week": (_vec(time=1), 604800.0), "weeks": (_vec(time=1), 604800.0),
    "yr": (_vec(time=1), 31557600.0), "year": (_vec(time=1), 31557600.0),
    # amount (base mol)
    "mol": (_vec(amount=1), 1.0), "mmol": (_vec(amount=1), 1e-3),
    "µmol": (_vec(amount=1), 1e-6), "umol": (_vec(amount=1), 1e-6),
    "nmol": (_vec(amount=1), 1e-9), "pmol": (_vec(amount=1), 1e-12),
    # pressure (base Pa)
    "pa": (_vec(pressure=1), 1.0), "kpa": (_vec(pressure=1), 1e3),
    "mpa": (_vec(pressure=1), 1e6), "mmhg": (_vec(pressure=1), 133.322),
    "cmhg": (_vec(pressure=1), 1333.22), "atm": (_vec(pressure=1), 101325.0),
    # biological activity (own dimension: cannot convert to mass blind)
    "iu": (_vec(activity=1), 1.0), "u": (_vec(activity=1), 1.0),
    "unit": (_vec(activity=1), 1.0), "units": (_vec(activity=1), 1.0),
    # count / ratio
    "count": (_vec(count=1), 1.0), "cells": (_vec(count=1), 1.0),
    "%": (ZERO, 0.01), "percent": (ZERO, 0.01),
    "proportion": (ZERO, 1.0), "fraction": (ZERO, 1.0),
    "ratio": (ZERO, 1.0), "‰": (ZERO, 0.001),
    # energy-ish / misc kept dimensionally honest
    "kcal": (_vec(mass=1, length=2, time=-2), 4184.0),
    "kj": (_vec(mass=1, length=2, time=-2), 1000.0),
    "j": (_vec(mass=1, length=2, time=-2), 1.0),
    "w": (_vec(mass=1, length=2, time=-3), 1.0),
    "ev": (_vec(mass=1, length=2, time=-2), 1.602176634e-19),
}

# Canonical display spelling per atom key (for canonical unit strings).
DISPLAY = {"µg": "µg", "ug": "µg", "mcg": "µg", "µm": "µm", "um": "µm",
           "µl": "µL", "ul": "µL", "l": "L", "ml": "mL", "dl": "dL",
           "µmol": "µmol", "umol": "µmol", "mmhg": "mmHg", "kpa": "kPa",
           "pa": "Pa", "mpa": "MPa", "iu": "IU", "u": "U", "unit": "U",
           "units": "U", "%": "%", "percent": "%", "proportion": "proportion",
           "fraction": "proportion", "ratio": "ratio", "‰": "‰",
           "day": "d", "days": "d", "week": "wk", "weeks": "wk",
           "hr": "h", "year": "yr", "cells": "cells", "count": "count"}

# Target unit per dimension signature (vector -> canonical target string).
# Amount concentration is preferred for clinical chemistry; the mass->
# amount bridge is applied at convert() time when a molar mass is known,
# so the mass-concentration target here is the no-bridge fallback.
TARGETS = {
    _vec(mass=1, length=-3): "mg/L",
    _vec(amount=1, length=-3): "mmol/L",
    _vec(pressure=1): "mmHg",
    ZERO: "%",
    _vec(mass=1, length=-2): "kg/m²",
    _vec(mass=1, time=-1): "mg/d",
    _vec(amount=1, time=-1): "mmol/d",
    _vec(activity=1, time=-1): "U/d",
    _vec(mass=1): "mg",
    _vec(amount=1): "mmol",
    _vec(length=1): "m",
    _vec(time=1): "d",
    _vec(count=1, length=-3): "cells/mL",
    _vec(mass=1, length=2, time=-2): "kJ",
}

# Molar masses (g/mol) for the mass<->amount concentration bridge.
MOLAR_MASS = {
    "glucose": 180.156, "cholesterol": 386.65, "ldl cholesterol": 386.65,
    "hdl cholesterol": 386.65, "creatinine": 113.12, "urea": 60.06,
    "uric acid": 168.11, "triglyceride": 885.7, "triglycerides": 885.7,
    "calcium": 40.078, "sodium": 22.99, "potassium": 39.098,
    "albumin": 66478.0, "bilirubin": 584.66,
}

_SUPER = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
          "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁻": "-"}


def _normalize(s):
    s = (s or "").strip()
    s = s.replace("μ", "µ").replace("Μ", "µ")
    s = s.replace("·", "·").replace("*", "·").replace("×", "·")
    s = s.replace("−", "-").replace("–", "-")
    out = []
    for ch in s:
        out.append(_SUPER.get(ch, ch))
    s = "".join(out)
    # superscript minus-digit sequences like m-2 -> m^-2
    s = re.sub(r"([A-Za-zµ%‰])-(?=\d)", r"\1^-", s)
    s = re.sub(r"\s+", "", s)
    return s


def _parse_factor(tok):
    """One factor like 'mg', 'm^-2', 'm2', 'L-1' -> (atom_key, exponent)."""
    m = re.fullmatch(r"([A-Za-zµ%‰]+)(?:\^(-?\d+)|(-?\d+))?", tok)
    if not m:
        return None
    atom = m.group(1).lower()
    exp = m.group(2) or m.group(3)
    return atom, int(exp) if exp else 1


def parse_unit(unit, extra_atoms=None):
    """Parse a unit expression.

    Returns dict(dim=vector, scale=float, canonical=str, atoms=[...])
    or None if any atom is unknown / the expression is malformed.
    ``scale`` converts a value in this unit to base-dimension units.
    """
    if unit is None:
        return None
    raw = _normalize(str(unit))
    if not raw or raw.lower() in ("none", "na", "-", "—"):
        return None
    atoms_table = dict(ATOMS)
    if extra_atoms:
        atoms_table.update(extra_atoms)
    parts = raw.split("/")
    if len(parts) > 2:
        return None
    dim = [0] * len(DIMS)
    scale = 1.0
    canon_parts = []
    for side, sign in ((parts[0], 1), (parts[1] if len(parts) == 2 else "", -1)):
        if not side:
            continue
        factors = [f for f in side.split("·") if f]
        # a side may also be juxtaposed like 'mgL-1'? not supported; '·' or '/' only
        side_canon = []
        for tok in factors:
            parsed = _parse_factor(tok)
            if not parsed:
                return None
            atom, exp = parsed
            if atom not in atoms_table:
                return None
            avec, ascale = atoms_table[atom]
            e = exp * sign
            for i in range(len(DIMS)):
                dim[i] += avec[i] * e
            scale *= ascale ** e
            disp = DISPLAY.get(atom, atom)
            sup = {"2": "²", "3": "³", "-1": "⁻¹", "-2": "⁻²", "-3": "⁻³"}
            side_canon.append(disp if exp == 1
                              else disp + sup.get(str(exp), f"^{exp}"))
        canon_parts.append("·".join(side_canon))
    canonical = canon_parts[0] if len(canon_parts) == 1 else "/".join(canon_parts)
    # '%' alone canonicalises to '%'; 'mmol/mol' stays as written compositionally
    return {"dim": tuple(dim), "scale": scale, "canonical": canonical,
            "raw": str(unit)}


_BASE_DISPLAY = {"mass": "mg", "length": "m", "time": "d", "amount": "mmol",
                 "pressure": "mmHg", "activity": "U", "count": "count"}


def compose_target(dim):
    """Compose a canonical target unit for any dimension signature, so a
    parsed compound unit always has somewhere principled to land."""
    num, den = [], []
    for name, exp in zip(DIMS, dim):
        if exp == 0:
            continue
        atom = _BASE_DISPLAY[name]
        piece = atom if abs(exp) == 1 else f"{atom}^{abs(exp)}"
        (num if exp > 0 else den).append(piece)
    if not num and not den:
        return "%"
    if not num:
        num = ["1"]
    out = "·".join(num)
    if den:
        out += "/" + "·".join(den)
    return out


def target_for(dim, substance=None, indicator=None, molar_mass=None):
    """Canonical target unit string for a dimension signature."""
    mass_conc = _vec(mass=1, length=-3)
    amount_conc = _vec(amount=1, length=-3)
    if dim == mass_conc and molar_mass:
        return "mmol/L"  # clinical convention when the bridge is known
    if dim == amount_conc:
        return "mmol/L"
    if dim in TARGETS:
        return TARGETS[dim]
    return compose_target(dim)


def convert(value, from_unit, to_unit=None, substance=None, indicator=None,
            extra_atoms=None, extra_molar=None):
    """Convert ``value`` from ``from_unit`` to ``to_unit`` (or the target).

    Returns dict(ok, value, unit, factor, formula, bridge) ; on failure
    ok=False with a machine-readable ``reason``:
      unknown_unit | dimension_mismatch | bridge_missing | no_target
    """
    src = parse_unit(from_unit, extra_atoms)
    if src is None:
        return {"ok": False, "reason": "unknown_unit"}
    molar = None
    table = dict(MOLAR_MASS)
    if extra_molar:
        table.update({str(k).lower(): v for k, v in extra_molar.items()})
    if substance:
        molar = table.get(str(substance).strip().lower())
    # HbA1c affine bridge (NGSP % <-> IFCC mmol/mol)
    ind = str(indicator or "").strip().lower()
    if ind in ("hba1c", "glycated hemoglobin", "glycated haemoglobin",
               "糖化血红蛋白"):
        fu = _normalize(str(from_unit)).lower()
        if fu in ("%", "percent"):
            out = (value - 2.15) * 10.929
            return {"ok": True, "value": out, "unit": "mmol/mol",
                    "factor": 10.929, "bridge": "hba1c_affine",
                    "formula": f"({value} - 2.15) * 10.929 = {fmt(out)} mmol/mol"}
        if fu in ("mmol/mol",):
            # canonical HbA1c target is IFCC mmol/mol; already canonical
            return {"ok": True, "value": value, "unit": "mmol/mol",
                    "factor": 1.0, "bridge": "hba1c_affine",
                    "formula": f"{value} mmol/mol (already IFCC canonical)"}
    if to_unit is None:
        to_unit = target_for(src["dim"], substance, indicator, molar)
        if to_unit is None:
            return {"ok": False, "reason": "no_target", "dim": src["dim"]}
    dst = parse_unit(to_unit, extra_atoms)
    if dst is None:
        return {"ok": False, "reason": "unknown_unit"}
    if src["dim"] == dst["dim"]:
        factor = src["scale"] / dst["scale"]
        out = value * factor
        return {"ok": True, "value": out, "unit": dst["canonical"],
                "factor": factor, "bridge": None,
                "formula": f"{value} * {factor:g} = {fmt(out)} {dst['canonical']}"}
    # mass concentration <-> amount concentration via molar mass
    mass_conc = _vec(mass=1, length=-3)
    amount_conc = _vec(amount=1, length=-3)
    if {src["dim"], dst["dim"]} == {mass_conc, amount_conc}:
        if not molar:
            return {"ok": False, "reason": "bridge_missing"}
        # value in base: mass conc g/m^3 ; amount conc mol/m^3
        if src["dim"] == mass_conc:
            base_mol = value * src["scale"] / molar
            out = base_mol / dst["scale"]
            formula = (f"{value} {src['canonical']} / {molar} g/mol "
                       f"= {fmt(out)} {dst['canonical']}")
        else:
            base_g = value * src["scale"] * molar
            out = base_g / dst["scale"]
            formula = (f"{value} {src['canonical']} * {molar} g/mol "
                       f"= {fmt(out)} {dst['canonical']}")
        return {"ok": True, "value": out, "unit": dst["canonical"],
                "factor": out / value if value else None,
                "bridge": f"molar_mass:{substance}={molar}", "formula": formula}
    return {"ok": False, "reason": "dimension_mismatch"}


def fmt(x):
    """Format a converted number without collapsing small values to 0."""
    if x is None:
        return ""
    if x == 0:
        return "0"
    s = f"{x:.6g}"
    return s
