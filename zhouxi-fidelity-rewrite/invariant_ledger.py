#!/usr/bin/env python3
"""Invariant-ledger fidelity rewrite pipeline (zhouxi #18).

Method: semantic invariant ledger + sentence-level constrained rewrite
+ number/entity/negation locks + diff audit.

The script does the mechanical core work:
  * reads the case input (.docx via stdlib zip/XML, .txt/.md with E0x
    markers, or .json with targets),
  * splits each target into sentences,
  * extracts a per-sentence invariant ledger (numbers+units, negation
    polarity & scope, citations, entities, modality/status class,
    direction, conditions, exceptions),
  * locates AI-style spans (stock phrases, repetition, vague
    intensifiers without quantities, overloaded sentences),
  * emits ONE flat file (rewrite.tsv) for the agent to fill,
  * validates every candidate sentence against its locks, falls back
    to the original sentence when a hard lock breaks (partial
    fallback, never a dropped sentence),
  * assembles result.json under the unified contract
    (case_id, result, evidence, status, uncertainties) plus a
    human-readable fidelity checklist, and prints MISSING lines for
    anything the contract still lacks.

Every sentence receives a final verdict; there is no pending bucket.

Usage (one command runs the whole pipeline — main path):
  python3 /skills/weekly-skill/invariant_ledger.py pipeline \
      --input-dir /input --workdir /app/work --outdir /app/output

`--input-dir` auto-discovery: reads /input/case.json for case_id,
output_contract and target info (several common field spellings are
accepted), then discovers the manuscript material under /input
(.docx/.txt/.md/.json; files named in case.json/task.md first, then
the remaining manuscript files). No placeholder substitution is
needed. The result is written directly to <outdir>/result.json
(default /app/output/result.json).

First run: writes a contract-complete artifact set (rewrite.tsv is
prefilled with the original sentences, result.json is assembled with
per-sentence verdicts). The agent then edits only the
rewrite_sentence column of rewrite.tsv and re-runs the same command;
the second run validates and assembles the final result.

Explicit mode (kept for self-tests): --input <case.docx|.txt|.json>
with optional --case-id / --targets.

Subcommands: pipeline (auto+build), auto, build, verify.
Exit codes: 0 = status 成功; 2 = 部分完成 (artifacts complete,
verdicts explain why); 1 = hard failure (input unreadable).
Python 3 standard library only.
"""
import argparse
import csv
import json
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

# ---------------------------------------------------------------- lexicons
UNITS = (r"(?:%|‰|mg/L|g/L|μg/L|ug/L|m/s|km/h|℃|°C|mm|cm|km|kg|mg|μg|"
         r"m|g|s|min|h|d|倍|株|例|次|个|项|组|年|月|日|阶段|人|份|条|种)")
NUM_RE = re.compile(
    r"\d+(?:\.\d+)?(?:\s*[-–~～]\s*\d+(?:\.\d+)?)?\s*" + UNITS + r"?")
CN_NUM_RE = re.compile(r"[一二三四五六七八九十百千万两]+(?:个|项|组|次|阶段|年|月|日|人|份|条|种|倍)")

NEG_ZH = ["未观察到", "未发现", "未见", "尚未", "未能", "没有", "未曾",
          "未", "无", "不", "非", "否"]
NEG_ZH_EXCLUDE = ["未来", "未必", "未知", "未免", "不仅", "不但", "不过",
                  "不论", "不管", "不妨", "不止", "无论", "无疑", "无非",
                  "非常", "非法", "否定", "否则"]
NEG_EN = ["no significant", "did not", "does not", "do not", "is not",
          "are not", "was not", "were not", "failed to", "without",
          "never", "not", "no", "cannot", "n't"]

CITATION_RES = [
    re.compile(r"\[[0-9][0-9,\-\s]*\]"),
    re.compile(r"[（(][^（）()]{1,60}?(?:19|20)\d{2}[a-z]?[）)]"),
    re.compile(r"\b[A-Z][a-zA-Z\-]+(?:\s+et\s+al\.)?,\s*(?:19|20)\d{2}[a-z]?\b"),
    re.compile(r"(?:19|20)\d{2}\s*年"),
]
FIG_RE = re.compile(r"(?:图|表|Fig\.?|Figure|Table)\s*\d+")
QUOTED_RE = re.compile(r"[“《]([^”》]{2,30})[”》]")
LATIN_RE = re.compile(r"\b[A-Z][A-Za-z0-9\-]{2,}(?:\s+[A-Z][A-Za-z0-9\-]+)*\b")
LATIN_STOP = {"The", "This", "That", "These", "Those", "Figure", "Table",
              "It", "In", "On", "For", "And", "But", "With", "From"}

MODALITY = {
    "planned": ["拟", "计划", "将要", "待", "尚未", "预计", "拟定",
                "proposed", "planned", "to be verified", "pending"],
    "completed": ["已完成", "已验证", "已确定", "已冻结", "完成了",
                  "completed", "verified", "confirmed"],
    "tentative": ["可能", "或许", "也许", "未必", "may", "might",
                  "could", "possibly", "suggests"],
    "strong": ["必然", "必须", "证明", "证实", "must", "prove",
               "proves", "demonstrates"],
    "causal": ["导致", "引起", "造成", "因为", "由于", "caused",
               "led to", "because"],
    "correlational": ["相关", "伴随", "associated", "correlated",
                      "correlation"],
    "example": ["构造示例", "构造的示例", "示例", "constructed example",
                "illustrative example"],
    "observed": ["观测到", "观察到", "实测", "observed", "measured"],
}
DIRECTION = {
    "up": ["增加", "升高", "提高", "上升", "高于", "增长", "higher",
           "increase", "increased"],
    "down": ["减少", "降低", "下降", "低于", "减小", "lower",
             "decrease", "decreased"],
    "same": ["一致", "相同", "consistent", "same"],
    "opposite": ["相反", "opposite", "contrary"],
}
CONDITION = ["仅当", "仅在", "只在", "条件下", "例外",
             "only when", "only", "except", "when"]
EXCEPTION = ["例外", "除", "except", "exception"]

STOCK_ZH = ["值得注意的是", "值得一提的是", "综上所述", "总而言之",
            "总的来说", "不难发现", "显而易见", "发挥了重要作用",
            "具有重要意义", "起到了重要作用", "众所周知", "毋庸置疑"]
STOCK_EN = ["it is worth noting", "it is important to note",
            "in conclusion", "in summary", "plays a crucial role",
            "plays an important role", "it goes without saying"]
VAGUE = ["显著", "明显", "大幅", "极大", "十分", "非常", "significantly",
         "greatly", "substantially"]

CONTRACT_FIELDS = ["case_id", "result", "evidence", "status", "uncertainties"]
DEFAULT_TARGETS = ["E%02d" % i for i in range(1, 9)]


# ---------------------------------------------------------------- utilities
def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def trace(workdir, event, **kw):
    path = os.path.join(workdir, "trace.jsonl")
    rec = {"ts": now_iso(), "event": event}
    rec.update(kw)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read_docx(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paras = []
    for p in root.iter("{%s}p" % ns["w"]):
        text = "".join(t.text or "" for t in p.iter("{%s}t" % ns["w"]))
        if text.strip():
            paras.append(text.strip())
    return "\n".join(paras)


# ------------------------------------------------------- case.json parsing
CASE_ID_KEYS = ["case_id", "caseId", "case_code", "caseCode", "case_no",
                "case_number", "id", "case"]
CONTRACT_KEYS = ["output_contract", "outputContract", "contract",
                 "output_fields", "outputFields", "required_fields",
                 "requiredFields", "output_schema", "schema_fields",
                 "fields"]
TARGET_KEYS = ["targets", "target_ids", "targetIds", "expected_targets",
               "rewrite_targets", "target_list", "passages", "segments",
               "flagged_passages", "editor_flagged"]
FILE_HINT_KEYS = ("file", "manuscript", "source", "input", "document",
                  "material", "attachment", "docx", "original")
KNOWN_EXTS = (".docx", ".txt", ".md", ".markdown", ".json")


def _first(d, keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, "", []):
            return d[k]
    return None


def parse_contract(case):
    """Extract output_contract field names; tolerant of common shapes:
    list of strings, list of {name/field/key} dicts, dict of fields,
    {'fields': [...]}, or a comma-separated string."""
    raw = _first(case, CONTRACT_KEYS) if isinstance(case, dict) else None
    fields = []

    def add(name):
        name = str(name or "").strip()
        if name and name not in fields:
            fields.append(name)

    if isinstance(raw, dict):
        inner = _first(raw, ["fields", "required", "properties",
                             "output_fields"])
        if inner is not None:
            return parse_contract({"output_contract": inner})
        for k in raw:
            add(k)
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, dict):
                add(_first(item, ["name", "field", "key", "id"]))
            else:
                add(item)
    elif isinstance(raw, str):
        for part in re.split(r"[,，;；\s]+", raw):
            add(part)
    return fields


def parse_targets_spec(case):
    """Return (expected_target_ids, {target_id: inline_text}) from a
    case dict; tolerant of list-of-strings, list-of-dicts, id->text
    dicts and plain counts."""
    raw = _first(case, TARGET_KEYS) if isinstance(case, dict) else None
    expected, inline = [], {}
    if isinstance(raw, int):
        expected = ["E%02d" % i for i in range(1, raw + 1)]
    elif isinstance(raw, dict):
        for k, v in raw.items():
            tid = str(k).strip()
            if not tid:
                continue
            expected.append(tid)
            text = (_first(v, ["text", "content", "passage", "original",
                               "body"]) if isinstance(v, dict) else v)
            if text:
                inline[tid] = str(text).strip()
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, dict):
                tid = _first(item, ["id", "target_id", "targetId",
                                    "name", "label"])
                if tid:
                    tid = str(tid).strip()
                    expected.append(tid)
                    text = _first(item, ["text", "content", "passage",
                                         "original", "body"])
                    if text:
                        inline[tid] = str(text).strip()
            elif item:
                expected.append(str(item).strip())
    elif isinstance(raw, str):
        expected = [p.strip() for p in re.split(r"[,，;；\s]+", raw)
                    if p.strip()]
    if not expected and isinstance(case, dict):
        cnt = _first(case, ["target_count", "num_targets",
                            "passage_count", "count"])
        if isinstance(cnt, int) and cnt > 0:
            expected = ["E%02d" % i for i in range(1, cnt + 1)]
    return expected, inline


def _collect_file_hints(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if (isinstance(v, str)
                    and any(h in str(k).lower() for h in FILE_HINT_KEYS)
                    and v.lower().endswith(KNOWN_EXTS)):
                out.append(v)
            _collect_file_hints(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_file_hints(v, out)
    elif isinstance(obj, str) and obj.lower().endswith(KNOWN_EXTS):
        out.append(obj)


def load_case_dir(input_dir):
    case, task_text = {}, ""
    if input_dir and os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            low = name.lower()
            if low == "case.json":
                try:
                    with open(os.path.join(input_dir, name),
                              encoding="utf-8") as f:
                        case = json.load(f)
                except Exception:
                    case = {}
            elif low in ("task.md", "task.txt"):
                try:
                    with open(os.path.join(input_dir, name),
                              encoding="utf-8", errors="replace") as f:
                        task_text = f.read()
                except Exception:
                    pass
    return (case if isinstance(case, dict) else {}), task_text


def load_input(path):
    """Return (case_id_hint, {target_id: text}, source_note)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        targets = {}
        if isinstance(data, dict):
            _, inline = parse_targets_spec(data)
            targets.update(inline)
            for k, v in data.items():
                if re.fullmatch(r"E\d{2}", str(k)) and isinstance(v, str):
                    targets[str(k)] = v.strip()
            return str(_first(data, CASE_ID_KEYS) or ""), targets, \
                "json targets"
        return "", targets, "json (no targets)"
    if ext == ".docx":
        text = read_docx(path)
        note = "docx paragraphs"
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        note = "plain text"
    targets = {}
    parts = re.split(r"(?m)^\s*(E\d{2})\b[\s:：、.\-]*", text)
    # parts: [pre, id, body, id, body, ...]
    for i in range(1, len(parts) - 1, 2):
        body = parts[i + 1].strip()
        body = re.split(r"(?m)^\s*E\d{2}\b", body)[0].strip()
        targets[parts[i]] = body
    if not targets and text.strip():
        targets["E01"] = text.strip()
        note += "; no E0x markers found, whole text treated as E01"
    return "", targets, note


def discover_input(input_dir):
    """Auto-discovery for --input-dir.

    Returns (case_id, targets, note, contract_fields, expected_hint,
    used_files). case.json supplies case_id / output_contract / target
    info; manuscript material is discovered under input_dir with
    case.json/task.md-named files first, then .json/.docx/.txt/.md
    manuscript files. Targets from several files are merged (first
    non-empty text for a target wins)."""
    case, task_text = load_case_dir(input_dir)
    case_id = str(_first(case, CASE_ID_KEYS) or "")
    contract = parse_contract(case)
    expected_hint, inline = parse_targets_spec(case)
    hints = []
    _collect_file_hints(case, hints)
    hints += re.findall(r"[\w\-.一-鿿]+\.(?:docx|txt|md|markdown|json)",
                        task_text or "")
    seen, hint_names = set(), []
    for h in hints:
        b = os.path.basename(str(h))
        if b.lower() not in ("case.json", "task.md", "task.txt") \
                and b not in seen:
            seen.add(b)
            hint_names.append(b)
    candidates = []
    for root, dirs, files in os.walk(input_dir):
        dirs.sort()
        for fn in sorted(files):
            if fn.lower() in ("case.json", "task.md", "task.txt"):
                continue
            if os.path.splitext(fn)[1].lower() in KNOWN_EXTS:
                candidates.append(os.path.join(root, fn))

    def rank(p):
        b = os.path.basename(p)
        hint_rank = hint_names.index(b) if b in hint_names else 1000
        ext_rank = {".json": 0, ".docx": 1, ".txt": 2, ".md": 3,
                    ".markdown": 3}.get(os.path.splitext(p)[1].lower(), 4)
        return (hint_rank, ext_rank, p)

    candidates.sort(key=rank)
    targets = dict(inline)
    notes, used = [], []
    if inline:
        notes.append("inline targets from case.json (%d)" % len(inline))
    for p in candidates:
        try:
            hint, tmap, note = load_input(p)
        except Exception as e:  # unreadable material: name it, keep going
            notes.append("%s unreadable (%s)"
                         % (os.path.basename(p), type(e).__name__))
            continue
        added = 0
        for tid, text in tmap.items():
            if text and not targets.get(tid):
                targets[tid] = text
                added += 1
        if tmap:
            used.append(os.path.basename(p))
            notes.append("%s: %s" % (os.path.basename(p), note))
        if not case_id and hint:
            case_id = str(hint)
        if not contract and p.lower().endswith(".json"):
            try:
                with open(p, encoding="utf-8") as f:
                    contract = parse_contract(json.load(f))
            except Exception:
                pass
    if not expected_hint and targets:
        nums = sorted(int(t[1:]) for t in targets
                      if re.fullmatch(r"E\d{2}", t))
        if nums:
            expected_hint = ["E%02d" % i for i in range(1, max(nums) + 1)]
        else:
            expected_hint = sorted(targets)
    note = "input-dir discovery: " + ("; ".join(notes) if notes
                                      else "no manuscript material found")
    return case_id, targets, note, contract, expected_hint, used


def resolve_dirs(args):
    """workdir defaults to /app/work; outdir defaults to /app/output
    for --input-dir runs and to <workdir>/output for legacy explicit
    --input runs that pass only --workdir."""
    workdir = getattr(args, "workdir", None) or "/app/work"
    outdir = getattr(args, "outdir", None)
    if not outdir:
        if getattr(args, "input_dir", None):
            outdir = "/app/output"
        elif getattr(args, "workdir", None):
            outdir = os.path.join(workdir, "output")
        else:
            outdir = "/app/output"
    return workdir, outdir


def split_sentences(text):
    s = text.strip()
    if not s:
        return []
    # protect decimals and abbreviations
    s = re.sub(r"(\d)\.(\d)", r"\1<DEC>\2", s)
    for ab in ["et al.", "Fig.", "e.g.", "i.e.", "Dr.", "vs.", "No."]:
        s = s.replace(ab, ab.replace(".", "<DOT>"))
    parts = re.split(r"(?<=[。！？；!?;])\s*|(?<=\.)\s+(?=[A-Z0-9“\"（(])", s)
    out = []
    for p in parts:
        p = p.replace("<DEC>", ".").replace("<DOT>", ".").strip()
        if p:
            out.append(p)
    return out


def encoding_damaged(text):
    if "\ufffd" in text:
        return True
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        return True
    if re.search(r"[À-ÿ]{3,}", text):  # mojibake run
        return True
    if "â€" in text or "Ã" in text:
        return True
    return False


# ---------------------------------------------------------------- extraction
def extract_numbers(text):
    out = []
    for m in NUM_RE.finditer(text):
        tok = re.sub(r"\s+", "", m.group(0))
        # split value / unit for the lock record
        vm = re.match(r"(\d+(?:\.\d+)?(?:[-–~～]\d+(?:\.\d+)?)?)(.*)", tok)
        out.append({"token": tok, "value": vm.group(1), "unit": vm.group(2)})
    for m in CN_NUM_RE.finditer(text):
        out.append({"token": m.group(0), "value": m.group(0), "unit": "cn"})
    return out


def extract_negations(text):
    hits = []
    i = 0
    low = text.lower()
    while i < len(text):
        excluded = False
        for ex in NEG_ZH_EXCLUDE:
            if text.startswith(ex, i):
                i += len(ex)
                excluded = True
                break
        if excluded:
            continue
        matched = False
        for neg in NEG_ZH:
            if text.startswith(neg, i):
                scope = text[i + len(neg): i + len(neg) + 6]
                hits.append({"marker": neg, "scope": scope, "pos": i})
                i += len(neg)
                matched = True
                break
        if not matched:
            i += 1
    for neg in NEG_EN:
        for m in re.finditer(r"\b" + re.escape(neg) + r"\b", low):
            hits.append({"marker": neg,
                         "scope": text[m.end(): m.end() + 24].strip(),
                         "pos": m.start()})
    return hits


def extract_citations(text):
    out = []
    spans = []
    for rx in CITATION_RES:
        for m in rx.finditer(text):
            if any(m.start() >= a and m.end() <= b for a, b in spans):
                continue
            spans.append((m.start(), m.end()))
            out.append(re.sub(r"\s+", " ", m.group(0)).strip())
    return out


def extract_entities(text):
    out = []
    for m in FIG_RE.finditer(text):
        out.append(re.sub(r"\s+", "", m.group(0)))
    for m in QUOTED_RE.finditer(text):
        out.append(m.group(1))
    for m in LATIN_RE.finditer(text):
        tok = m.group(0)
        if tok.split()[0] in LATIN_STOP and len(tok.split()) == 1:
            continue
        if tok not in out:
            out.append(tok)
    return out


def class_hits(text, table):
    low = text.lower()
    out = {}
    for cls, words in table.items():
        hits = [w for w in words
                if (w in text if re.search(r"[\u4e00-\u9fff]", w)
                    else re.search(r"\b" + re.escape(w) + r"\b", low))]
        if hits:
            out[cls] = hits
    return out


def condition_hits(text):
    low = text.lower()
    hits = []
    for w in CONDITION:
        if re.search(r"[\u4e00-\u9fff]", w):
            if w in text:
                hits.append(w)
        elif re.search(r"\b" + re.escape(w) + r"\b", low):
            hits.append(w)
    # 当…时 / 除…外 are pattern conditions; bare 当/除/在/仅 are not
    # (仅 inside 不仅 must not count as a condition marker).
    if re.search(r"当[^。；]{1,20}?时", text):
        hits.append("当…时")
    if re.search(r"除[^。；]{1,20}?外", text):
        hits.append("除…外")
    return hits


def sentence_ledger(sent):
    return {
        "numbers": extract_numbers(sent),
        "negations": extract_negations(sent),
        "citations": extract_citations(sent),
        "entities": extract_entities(sent),
        "modality": class_hits(sent, MODALITY),
        "direction": class_hits(sent, DIRECTION),
        "conditions": condition_hits(sent),
        "exception": [w for w in EXCEPTION if w in sent.lower()],
        "encoding_damaged": encoding_damaged(sent),
    }


def ai_spans(sent, target_text):
    spans = []
    low = sent.lower()
    for w in STOCK_ZH:
        if w in sent:
            spans.append({"kind": "stock_phrase", "text": w})
    for w in STOCK_EN:
        if w in low:
            spans.append({"kind": "stock_phrase", "text": w})
    nums = extract_numbers(sent)
    for w in VAGUE:
        if (w in sent or w in low) and not nums:
            spans.append({"kind": "vague_without_quantity", "text": w})
    # repetition: an 8-char window repeated inside the target
    seen = {}
    for i in range(max(0, len(target_text) - 8)):
        gram = target_text[i:i + 8]
        if gram in seen and i - seen[gram] >= 8:
            if sent.find(gram[:6]) >= 0:
                spans.append({"kind": "repetition", "text": gram})
                break
        seen.setdefault(gram, i)
    zh_len = len(re.findall(r"[\u4e00-\u9fff]", sent))
    words = len(sent.split())
    if zh_len > 70 or words > 38:
        spans.append({"kind": "overloaded_sentence",
                      "text": "zh_chars=%d words=%d" % (zh_len, words)})
    return spans


# ---------------------------------------------------------------- validation
def validate_sentence(orig, cand, ledger, spans):
    """Return (verdict, reasons, hard_fail). Verdict is always final."""
    reasons = []
    hard = False
    if encoding_damaged(orig):
        return ("编码损坏-回退原文", ["原文句含编码损坏标记，保留原文并记入 uncertainties"], True)
    if encoding_damaged(cand):
        return ("已回退原文（保真兜底）", ["候选句编码损坏"], True)
    if not cand.strip():
        return ("已回退原文（保真兜底）", ["候选句为空"], True)

    # numbers: token multiset must match exactly (12 != 120, unit locked)
    o_num = Counter(n["token"] for n in ledger["numbers"])
    c_num = Counter(n["token"] for n in extract_numbers(cand))
    if o_num != c_num:
        hard = True
        reasons.append("数字/单位锁破裂: 原文=%s 候选=%s"
                       % (sorted(o_num), sorted(c_num)))
    # negation polarity + scope
    o_neg = ledger["negations"]
    c_neg = extract_negations(cand)
    if bool(o_neg) != bool(c_neg):
        hard = True
        reasons.append("否定极性翻转: 原文否定=%s 候选否定=%s"
                       % ([n["marker"] for n in o_neg],
                          [n["marker"] for n in c_neg]))
    elif o_neg:
        scope_ok = any(
            any(ch in cand for ch in n["scope"][:4] if ch.strip())
            for n in o_neg)
        if not scope_ok:
            hard = True
            reasons.append("否定范围漂移: 原文否定辖域=%s 在候选中无对应"
                           % [n["scope"] for n in o_neg])
    # citations exact
    o_cit = Counter(ledger["citations"])
    c_cit = Counter(extract_citations(cand))
    if o_cit != c_cit:
        hard = True
        reasons.append("引用锁破裂: 原文=%s 候选=%s"
                       % (sorted(o_cit), sorted(c_cit)))
    # entities present
    missing_ent = [e for e in ledger["entities"] if e not in cand]
    if missing_ent:
        hard = True
        reasons.append("实体/术语丢失: %s" % missing_ent)
    # modality transitions
    o_mod = set(ledger["modality"])
    c_mod = set(class_hits(cand, MODALITY))
    if "planned" in o_mod and "planned" not in c_mod:
        hard = True
        reasons.append("状态类丢失: planned（拟/待）被抹除")
    if "completed" in c_mod and "completed" not in o_mod:
        hard = True
        reasons.append("状态升级: 新增 completed（已完成/已确定）")
    if "tentative" in o_mod and "tentative" not in c_mod:
        hard = True
        reasons.append("情态升级: tentative（可能）丢失")
    if "strong" in c_mod and "strong" not in o_mod:
        hard = True
        reasons.append("论断升级: 新增 strong（必然/证明）")
    if "causal" in c_mod and "causal" not in o_mod:
        hard = True
        reasons.append("关系升级: 相关被写成因果（causal 新增）")
    if "example" in o_mod and "example" not in c_mod:
        hard = True
        reasons.append("示例状态丢失: 构造示例标记被抹除")
    if "observed" in c_mod and "observed" not in o_mod and "example" in o_mod:
        hard = True
        reasons.append("示例被写成观测: observed 新增而原文为构造示例")
    # direction classes
    o_dir = set(ledger["direction"])
    c_dir = set(class_hits(cand, DIRECTION))
    if o_dir != c_dir:
        hard = True
        reasons.append("方向锁破裂: 原文=%s 候选=%s"
                       % (sorted(o_dir), sorted(c_dir)))
    # conditions / exception
    if ledger["conditions"] and not condition_hits(cand):
        hard = True
        reasons.append("条件丢失: 原文条件=%s" % ledger["conditions"])
    if ledger["exception"] and not [w for w in EXCEPTION if w in cand.lower()]:
        hard = True
        reasons.append("例外丢失: 原文例外标记=%s" % ledger["exception"])
    # over-deletion: legitimate echo compression shortens a sentence,
    # so the floor is lower when the original carries a repetition span.
    floor = 0.30 if any(s["kind"] == "repetition" for s in spans) else 0.45
    if len(orig) >= 20 and len(cand) / max(1, len(orig)) < floor:
        hard = True
        reasons.append("过度删改: 长度比=%.2f（下限 %.2f）"
                       % (len(cand) / len(orig), floor))

    if hard:
        return ("已回退原文（保真兜底）", reasons, True)

    # improvement audit (soft): AI spans must shrink
    c_spans = ai_spans(cand, cand)
    o_stock = [s for s in spans if s["kind"] in ("stock_phrase", "repetition")]
    c_stock = [s for s in c_spans if s["kind"] in ("stock_phrase", "repetition")]
    if cand.strip() == orig.strip():
        if spans:
            return ("需修复：未改善",
                    ["候选与原文相同，但原文含 AI 特征 %s"
                     % [s["kind"] for s in spans]], False)
        return ("通过（原样保留）", ["无 AI 特征且全部锁通过，原样保留成立"], False)
    if o_stock and len(c_stock) >= len(o_stock):
        return ("需修复：改善不足",
                ["套话/重复未减少: 原文=%s 候选=%s"
                 % ([s["text"] for s in o_stock], [s["text"] for s in c_stock])],
                False)
    return ("通过", ["全部硬锁通过，AI 特征已减少"], False)


# ---------------------------------------------------------------- pipeline
def do_auto(args):
    workdir, outdir = resolve_dirs(args)
    args.workdir, args.outdir = workdir, outdir
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)
    contract, expected_hint, used = [], [], []
    if getattr(args, "input_dir", None):
        case_hint, targets, note, contract, expected_hint, used = \
            discover_input(args.input_dir)
        input_desc = os.path.abspath(args.input_dir)
    else:
        case_hint, targets, note = load_input(args.input)
        input_desc = os.path.abspath(args.input)
        if args.input.lower().endswith(".json"):
            try:
                with open(args.input, encoding="utf-8") as f:
                    data = json.load(f)
                contract = parse_contract(data)
                expected_hint, _ = parse_targets_spec(data)
            except Exception:
                pass
    case_id = args.case_id or case_hint or "UNKNOWN"
    if args.targets:
        expected = [t.strip() for t in args.targets.split(",") if t.strip()]
    elif expected_hint:
        expected = expected_hint
    else:
        expected = DEFAULT_TARGETS
    ledger = {}
    spans_all = {}
    rows = []
    uncertainties = []
    for tid in expected:
        text = targets.get(tid, "")
        if not text:
            uncertainties.append("目标 %s 在输入中缺失，未虚构其内容" % tid)
            ledger[tid] = []
            spans_all[tid] = []
            continue
        sents = split_sentences(text)
        ledger[tid] = []
        spans_all[tid] = []
        for idx, sent in enumerate(sents):
            led = sentence_ledger(sent)
            sp = ai_spans(sent, text)
            ledger[tid].append({"sent_idx": idx, "sentence": sent,
                                "ledger": led})
            spans_all[tid].append({"sent_idx": idx, "spans": sp})
            rows.append({"target_id": tid, "sent_idx": idx,
                         "original_sentence": sent,
                         "rewrite_sentence": sent, "note": ""})
            if led["encoding_damaged"]:
                uncertainties.append(
                    "%s 句 %d 含编码损坏标记，已按回退原文处理" % (tid, idx))
    with open(os.path.join(args.workdir, "invariants.json"), "w",
              encoding="utf-8") as f:
        json.dump({"case_id": case_id, "source": note,
                   "expected_targets": expected, "ledger": ledger},
                  f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.workdir, "ai_spans.json"), "w",
              encoding="utf-8") as f:
        json.dump(spans_all, f, ensure_ascii=False, indent=2)
    tsv_path = os.path.join(args.workdir, "rewrite.tsv")
    if not os.path.exists(tsv_path) or args.force:
        with open(tsv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(
                f, delimiter="\t",
                fieldnames=["target_id", "sent_idx", "original_sentence",
                            "rewrite_sentence", "note"])
            w.writeheader()
            w.writerows(rows)
    with open(os.path.join(args.workdir, "meta.json"), "w",
              encoding="utf-8") as f:
        json.dump({"case_id": case_id, "input": input_desc,
                   "input_dir": (os.path.abspath(args.input_dir)
                                 if getattr(args, "input_dir", None)
                                 else ""),
                   "discovered_files": used,
                   "workdir": os.path.abspath(workdir),
                   "outdir": os.path.abspath(outdir),
                   "contract_fields": contract or CONTRACT_FIELDS,
                   "source_note": note, "expected_targets": expected,
                   "auto_uncertainties": uncertainties},
                  f, ensure_ascii=False, indent=2)
    trace(args.workdir, "auto", case_id=case_id, targets=sorted(targets),
          sentences=len(rows))
    print("AUTO done: case=%s targets=%s sentences=%d -> %s (outdir=%s)"
          % (case_id, sorted(targets), len(rows), tsv_path, outdir))
    return 0


def do_build(args):
    workdir = args.workdir
    with open(os.path.join(workdir, "invariants.json"), encoding="utf-8") as f:
        inv = json.load(f)
    with open(os.path.join(workdir, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    case_id = meta["case_id"]
    expected = meta["expected_targets"]
    cand = {}
    tsv_path = os.path.join(workdir, "rewrite.tsv")
    missing = []
    if os.path.exists(tsv_path):
        with open(tsv_path, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                cand[(row["target_id"], int(row["sent_idx"]))] = row
    else:
        missing.append("rewrite.tsv")

    replacements = []
    checklist = []
    audit = []
    uncertainties = list(meta.get("auto_uncertainties", []))
    all_pass = True
    for tid in expected:
        entries = inv["ledger"].get(tid, [])
        if not entries:
            missing.append("target %s (input missing)" % tid)
            replacements.append({
                "target_id": tid, "replacement_text": "",
                "verdict": "输入缺失-未虚构",
                "sentences": []})
            checklist.append({"target_id": tid, "item": "目标存在性",
                              "conclusion": "输入缺失，未虚构内容"})
            all_pass = False
            continue
        out_sents = []
        sent_records = []
        target_pass = True
        # citation attachment: citation sentence index must not move
        orig_cit_idx = {}
        for e in entries:
            for c in e["ledger"]["citations"]:
                orig_cit_idx.setdefault(c, e["sent_idx"])
        cand_cit_idx = {}
        for e in entries:
            row = cand.get((tid, e["sent_idx"]), {})
            ctext = (row.get("rewrite_sentence") or "").strip()
            for c in extract_citations(ctext):
                cand_cit_idx.setdefault(c, e["sent_idx"])
        moved = [c for c, i in orig_cit_idx.items()
                 if c in cand_cit_idx and cand_cit_idx[c] != i]
        for e in entries:
            idx = e["sent_idx"]
            orig = e["sentence"]
            row = cand.get((tid, idx))
            if row is None:
                missing.append("rewrite row %s/%d" % (tid, idx))
                ctext = ""
                note = ""
            else:
                ctext = (row.get("rewrite_sentence") or "").strip()
                note = (row.get("note") or "").strip()
            spans = ai_spans(orig, orig)
            verdict, reasons, hard = validate_sentence(
                orig, ctext, e["ledger"], spans)
            if moved and any(c in orig for c in moved) and not hard:
                verdict, hard = "已回退原文（保真兜底）", True
                reasons = reasons + ["引文移位: %s 离开原句" % moved]
            if verdict == "通过（原样保留）" and note.upper().startswith("RETAIN"):
                reasons = reasons + ["保留理由: " + note]
            final = orig if hard else ctext
            if verdict not in ("通过", "通过（原样保留）"):
                target_pass = False
                all_pass = False
            out_sents.append(final)
            sent_records.append({
                "sent_idx": idx, "original": orig, "candidate": ctext,
                "final": final, "verdict": verdict, "reasons": reasons,
                "ai_spans": spans, "note": note})
            audit.append({"target_id": tid, "sent_idx": idx,
                          "verdict": verdict, "reasons": reasons,
                          "locks": {
                              "numbers": [n["token"] for n in e["ledger"]["numbers"]],
                              "negations": [n["marker"] for n in e["ledger"]["negations"]],
                              "citations": e["ledger"]["citations"],
                              "entities": e["ledger"]["entities"],
                              "modality": sorted(e["ledger"]["modality"]),
                              "direction": sorted(e["ledger"]["direction"])}})
            for item, vals in [
                    ("数字/单位", [n["token"] for n in e["ledger"]["numbers"]]),
                    ("否定极性", [n["marker"] for n in e["ledger"]["negations"]]),
                    ("引用", e["ledger"]["citations"]),
                    ("实体/术语", e["ledger"]["entities"]),
                    ("状态/情态类", sorted(e["ledger"]["modality"])),
                    ("方向", sorted(e["ledger"]["direction"]))]:
                checklist.append({
                    "target_id": tid, "sent_idx": idx, "item": item,
                    "original_value": vals,
                    "conclusion": ("已回退原文保真" if hard else
                                   ("候选句中核验通过" if vals else "原文无此项，候选未新增"))})
        replacements.append({
            "target_id": tid,
            "replacement_text": "".join(out_sents),
            "verdict": "通过" if target_pass else "部分完成（逐句结论见 sentences）",
            "sentences": sent_records})
    # contract fields: from case.json via meta (several spellings were
    # normalized at auto time); --case may refresh them at build time.
    contract = list(meta.get("contract_fields") or CONTRACT_FIELDS)
    case_arg = getattr(args, "case", None)
    if case_arg and os.path.exists(case_arg):
        try:
            with open(case_arg, encoding="utf-8") as f:
                refreshed = parse_contract(json.load(f))
            if refreshed:
                contract = refreshed
        except Exception:
            pass
    # human-readable checklist (also serves report-style contract fields)
    lines = ["# 保真核对表（case %s）" % case_id, "",
             "status: %s" % ("成功" if all_pass and not missing
                             else "部分完成"), ""]
    for r in replacements:
        lines.append("## %s — %s" % (r["target_id"], r["verdict"]))
        lines.append("")
        lines.append("替换稿：%s" % (r["replacement_text"] or "（输入缺失）"))
        lines.append("")
        for s in r["sentences"]:
            lines.append("- 句 %d [%s] %s" % (s["sent_idx"], s["verdict"],
                                               "; ".join(s["reasons"])))
        lines.append("")
    checklist_md = "\n".join(lines)
    status = "成功" if all_pass and not missing else "部分完成"
    status_reason = ("全部目标逐句通过硬锁与改善审计" if status == "成功"
                     else "存在未通过句或缺失项，逐句结论与回退记录见 evidence.diff_audit")
    result_obj = {
        "case_id": case_id,
        "result": {
            "replacements": replacements,
            "fidelity_checklist": checklist,
        },
        "evidence": {
            "source": meta.get("source_note", ""),
            "input": meta.get("input", ""),
            "discovered_files": meta.get("discovered_files", []),
            "invariant_ledger_file": "invariants.json",
            "ai_spans_file": "ai_spans.json",
            "diff_audit": audit,
            "method": "语义不变量账本 + 句级受限改写 + 数字/实体/否定锁 + diff 审计",
            "contract_fields": contract,
        },
        "status": status,
        "status_reason": status_reason,
        "uncertainties": uncertainties,
    }
    # fill every contract field by exact name or honest alias; a field
    # with no honest source stays null, is named in MISSING and forces
    # status=部分完成 (never invented).
    alias_values = {
        "replacements": replacements,
        "fidelity_checklist": checklist,
        "checklist": checklist,
        "diff_audit": audit,
        "audit": audit,
        "report": checklist_md,
        "report_markdown": checklist_md,
        "fidelity_checklist_markdown": checklist_md,
        "method": result_obj["evidence"]["method"],
        "method_note": result_obj["evidence"]["method"],
        "result_status": status,
        "outcome": status,
        "summary": "case=%s status=%s targets=%s verdicts=%s"
                   % (case_id, status, expected,
                      dict(Counter(s["verdict"] for r in replacements
                                   for s in r["sentences"]))),
    }
    unfilled = []
    for field in contract:
        if field in result_obj:
            continue
        if field in alias_values:
            result_obj[field] = alias_values[field]
        else:
            result_obj[field] = None
            unfilled.append(field)
    if unfilled:
        result_obj["evidence"]["unfilled_contract_fields"] = unfilled
        for field in unfilled:
            missing.append("contract field %s (no honest source)" % field)
        if result_obj["status"] == "成功":
            result_obj["status"] = "部分完成"
            result_obj["status_reason"] = \
                "存在无诚实来源的契约字段: %s" % unfilled
            status = result_obj["status"]
    lines[2] = "status: %s — %s" % (result_obj["status"],
                                    result_obj["status_reason"])
    checklist_md = "\n".join(lines)
    for field in ("report", "report_markdown",
                  "fidelity_checklist_markdown"):
        if field in result_obj and field in contract:
            result_obj[field] = checklist_md
    # write DIRECTLY to outdir/result.json (default /app/output);
    # <workdir>/output keeps a copy for legacy explicit-mode runs.
    outdir = (getattr(args, "outdir", None) or meta.get("outdir")
              or os.path.join(workdir, "output"))
    write_dirs = [outdir]
    legacy_dir = os.path.join(workdir, "output")
    if os.path.abspath(legacy_dir) != os.path.abspath(outdir):
        write_dirs.append(legacy_dir)
    out_path = os.path.join(outdir, "result.json")
    for d in write_dirs:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result_obj, f, ensure_ascii=False, indent=2)
        with open(os.path.join(d, "fidelity_checklist.md"), "w",
                  encoding="utf-8") as f:
            f.write(checklist_md)
    # ledger artifacts travel with the deliverable set
    for name in ("invariants.json", "ai_spans.json"):
        src = os.path.join(workdir, name)
        if os.path.exists(src):
            with open(src, encoding="utf-8") as f:
                payload = f.read()
            with open(os.path.join(outdir, name), "w",
                      encoding="utf-8") as f:
                f.write(payload)
    for field in contract:
        if field not in result_obj:
            missing.append("contract field %s" % field)
    for m in missing:
        print("MISSING: %s" % m)
    print("BUILD done: status=%s result=%s verdicts=%s"
          % (status, out_path,
             Counter(s["verdict"] for r in replacements for s in r["sentences"])))
    trace(workdir, "build", status=status, missing=missing)
    return 0 if status == "成功" else 2


def do_verify(args):
    workdir = getattr(args, "workdir", None) or "/app/work"
    meta = {}
    meta_path = os.path.join(workdir, "meta.json")
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
    # locate the result by outdir first (the deliverable location),
    # then the outdir recorded at auto time, then legacy locations.
    candidates = []
    if getattr(args, "outdir", None):
        candidates.append(os.path.join(args.outdir, "result.json"))
    if meta.get("outdir"):
        candidates.append(os.path.join(meta["outdir"], "result.json"))
    candidates.append(os.path.join(workdir, "output", "result.json"))
    candidates.append("/app/output/result.json")
    path = next((c for c in candidates if os.path.exists(c)), candidates[0])
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    contract = list(meta.get("contract_fields") or [])
    case_arg = getattr(args, "case", None)
    if case_arg and os.path.exists(case_arg):
        try:
            with open(case_arg, encoding="utf-8") as f:
                case_obj = json.load(f)
            contract = parse_contract(case_obj) or contract
            expected, _ = parse_targets_spec(case_obj)
        except Exception:
            expected = []
    else:
        expected = []
    if not contract:
        contract = list(obj.get("evidence", {}).get("contract_fields")
                        or CONTRACT_FIELDS)
    if not expected:
        expected = meta.get("expected_targets") or \
            [r.get("target_id") for r in
             obj.get("result", {}).get("replacements", [])]
    missing = [fld for fld in contract if fld not in obj]
    reps = obj.get("result", {}).get("replacements", [])
    got = [r["target_id"] for r in reps]
    for t in expected:
        if t not in got:
            missing.append("replacement %s" % t)
    for r in reps:
        for s in r.get("sentences", []):
            if not s.get("verdict"):
                missing.append("verdict %s/%s" % (r["target_id"], s.get("sent_idx")))
    for m in missing:
        print("MISSING: %s" % m)
    print("VERIFY: %s result=%s fields=%s targets=%s status=%s"
          % ("PASS" if not missing else "FAIL", path,
             [fld for fld in contract if fld in obj], got,
             obj.get("status")))
    if os.path.isdir(workdir):
        trace(workdir, "verify", missing=missing)
    return 0 if not missing else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["pipeline", "auto", "build", "verify"])
    ap.add_argument("--input", default="",
                    help="explicit single input file (legacy/self-test mode)")
    ap.add_argument("--input-dir", "--input_dir", dest="input_dir",
                    default="",
                    help="auto-discovery input directory (main path: /input)")
    ap.add_argument("--workdir", "--work-dir", dest="workdir", default="",
                    help="work directory (main path: /app/work)")
    ap.add_argument("--outdir", "--out-dir", dest="outdir", default="",
                    help="deliverable directory; result.json is written "
                         "directly here (main path: /app/output)")
    ap.add_argument("--case-id", default="")
    ap.add_argument("--case", default="",
                    help="optional case.json path for build/verify")
    ap.add_argument("--targets", default="")
    ap.add_argument("--force", action="store_true",
                    help="rewrite.tsv already exists: regenerate it")
    args = ap.parse_args()
    if args.command in ("pipeline", "auto"):
        if not args.input and not args.input_dir:
            if os.path.isdir("/input"):
                args.input_dir = "/input"
            else:
                print("ERROR: --input-dir (or --input) is required for %s"
                      % args.command)
                return 1
        rc = do_auto(args)
        if rc != 0 or args.command == "auto":
            return rc
        return do_build(args)
    if args.command == "build":
        if not args.workdir:
            args.workdir = "/app/work"
        return do_build(args)
    return do_verify(args)


if __name__ == "__main__":
    sys.exit(main())
