#!/usr/bin/env python3
"""Evidence ledger extraction for zhouxi-paper-slides.

Reads the actual source material (markdown/text, PDF via pdftotext when
available) and builds a verbatim ledger: every quantity, figure, table,
section and negative result the deck is allowed to state. Nothing outside
the ledger may appear on a slide.
"""
import json
import os
import re
import subprocess
import sys

UNITS = ["mmol/L", "mg/dL", "mmHg", "kg/m2", "kg", "cm", "mm", "%", "min",
         "s", "h", "m", "km", "°C", "pH", "周", "天", "例", "人", "次",
         "mg", "g", "ml", "L", "IU", "分", "岁"]
UNIT_ALT = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))
NUM_RE = re.compile(r"(?<![A-Za-z0-9§_.\-])(-?\d+(?:\.\d+)?)\s*(" + UNIT_ALT + r")?(?![A-Za-z0-9])")
P_RE = re.compile(r"[pP]\s*([<>=])\s*(0?\.\d+)")
FIG_RE = re.compile(r"(?:Fig\.?|Figure|图)\s*(\d+)", re.IGNORECASE)
TAB_RE = re.compile(r"(?:Table|表)\s*(\d+)", re.IGNORECASE)
NEG_WORDS = ["无统计学意义", "无显著", "未见显著", "未达显著", "差异无统计学",
             "no significant", "not significant", "n.s.", "阴性", "未见明显差异"]
LIMIT_WORDS = ["局限", "限制", "limitation", "不足", "随访时间短",
               "未设盲", "样本量有限"]
PRIMARY_WORDS = ["主要终点", "主要结局", "primary endpoint", "primary outcome",
                 "主要结果", "headline"]


def norm_num(v):
    v = v.replace("−", "-").replace(",", "").strip()
    try:
        f = float(v)
    except ValueError:
        return v
    s = ("%f" % f).rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def extract_numbers(text):
    out = []
    for m in NUM_RE.finditer(text):
        val, unit = norm_num(m.group(1)), (m.group(2) or "")
        # skip bare small integers that are clearly list markers / years handled by caller context
        out.append({"value": val, "unit": unit, "raw": m.group(0).strip(),
                    "pos": m.start()})
    return out


def split_sentences(text):
    parts = re.split(r"(?<=[。！？])\s*|(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if p and len(p.strip()) >= 4]


def read_materials(input_dir):
    """Return list of (relpath, text). Excludes task.md and case.json."""
    docs = []
    for root, _dirs, files in os.walk(input_dir):
        for fn in sorted(files):
            if fn in ("task.md", "case.json"):
                continue
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, input_dir)
            low = fn.lower()
            if low.endswith((".md", ".txt")):
                with open(path, encoding="utf-8", errors="replace") as f:
                    docs.append((rel, f.read()))
            elif low.endswith(".pdf"):
                try:
                    r = subprocess.run(["pdftotext", "-layout", path, "-"],
                                       capture_output=True, text=True, timeout=120)
                    if r.returncode == 0 and r.stdout.strip():
                        docs.append((rel, r.stdout))
                    else:
                        docs.append((rel, ""))
                except Exception:
                    docs.append((rel, ""))
    return docs


def build_ledger(input_dir):
    docs = read_materials(input_dir)
    entries, figures, tables, sections = [], {}, {}, []
    seq = 0

    def add(kind, text, source, locator, extra=None):
        nonlocal seq
        seq += 1
        e = {"id": "E%03d" % seq, "kind": kind, "text": text.strip(),
             "source": source, "locator": locator}
        if extra:
            e.update(extra)
        entries.append(e)
        return e

    readable = [(s, t) for s, t in docs if t.strip()]
    for source, text in readable:
        cur_section = ""
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("#"):
                cur_section = s.lstrip("#").strip()
                if cur_section and cur_section not in sections:
                    sections.append(cur_section)
                continue
            if not s or s.startswith(">"):
                continue
            for sent in split_sentences(s):
                nums = extract_numbers(sent)
                pms = P_RE.findall(sent)
                is_neg = any(w in sent for w in NEG_WORDS) or any(
                    (op in (">", "=") and float(v) > 0.05) for op, v in pms)
                in_limit_section = any(w in cur_section for w in
                                       ("局限", "限制", "limitation", "Limitation"))
                is_limit = in_limit_section or any(w in sent for w in LIMIT_WORDS)
                sig_p = any(float(v) < 0.05 for _op, v in pms)
                is_primary = any(w in sent for w in PRIMARY_WORDS) or (
                    sig_p and any(n["unit"] == "%" for n in nums))
                for fm in FIG_RE.finditer(sent):
                    fid = "Fig. " + fm.group(1)
                    figures.setdefault(fid, {"id": fid, "caption": sent,
                                             "source": source, "locator": cur_section})
                for tm in TAB_RE.finditer(sent):
                    tid = "Table " + tm.group(1)
                    tables.setdefault(tid, {"id": tid, "caption": sent,
                                            "source": source, "locator": cur_section})
                if is_neg:
                    add("negative", sent, source, cur_section,
                        {"numbers": nums, "must_include": True,
                         "verdict": "negative result — must be presented, never dropped"})
                elif is_limit:
                    add("limitation", sent, source, cur_section,
                        {"numbers": nums, "must_include": True,
                         "verdict": "stated limitation — bounds every claim"})
                elif nums:
                    add("quantity", sent, source, cur_section,
                        {"numbers": nums, "must_include": bool(is_primary),
                         "verdict": "primary endpoint quantity" if is_primary
                         else "reported quantity"})
                elif len(sent) >= 20:
                    add("claim", sent, source, cur_section,
                        {"numbers": [], "must_include": False,
                         "verdict": "qualitative claim"})
    numbers_index = {}
    for e in entries:
        for n in e.get("numbers", []):
            numbers_index.setdefault((n["value"], n["unit"]), []).append(e["id"])
            numbers_index.setdefault((n["value"], ""), []).append(e["id"])
    return {
        "sources": [s for s, _ in docs],
        "unreadable_sources": [s for s, t in docs if not t.strip()],
        "sections": sections,
        "entries": entries,
        "figures": sorted(figures.values(), key=lambda x: x["id"]),
        "tables": sorted(tables.values(), key=lambda x: x["id"]),
        "numbers_index": {"%s|%s" % k: v for k, v in numbers_index.items()},
        "counts": {"entries": len(entries),
                   "quantities": sum(1 for e in entries if e["kind"] == "quantity"),
                   "negatives": sum(1 for e in entries if e["kind"] == "negative"),
                   "limitations": sum(1 for e in entries if e["kind"] == "limitation"),
                   "figures": len(figures), "tables": len(tables)},
    }


if __name__ == "__main__":
    led = build_ledger(sys.argv[1])
    print(json.dumps(led["counts"], ensure_ascii=False))
