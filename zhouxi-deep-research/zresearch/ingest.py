"""Ingest: read case/task/materials, provenance years, encoding repair, screening.

Distinctive choices vs a ledger-first design:
- Publication year is taken ONLY from header/metadata zones; years cited in
  body text are recorded separately and never promoted to publication year.
- Mojibake (UTF-8 bytes mis-decoded as latin-1/cp1252, expressed as text)
  is detected and repair-attempted; the outcome is a per-record conclusion.
- Screening uses token-boundary matching so substrings never count as hits
  (e.g. 'stable' inside 'unstable', '稳定' inside '不稳定').
"""
import csv
import hashlib
import io
import json
import re
import zlib
from pathlib import Path

MOJIBAKE_MARKERS = ["Ã", "Â", "â€", "æ", "ç", "å", "�", "ï¼", "ã€"]


def read_case(case_path):
    data = json.loads(Path(case_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("case.json must be a JSON object")
    return data


def case_id_of(case, case_path):
    for k in ("case_id", "caseId", "id", "case"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return Path(case_path).stem or "unknown-case"


def contract_fields(case):
    raw = case.get("output_contract") or case.get("outputContract") or case.get("contract")
    fields = []
    def add(name):
        if isinstance(name, str) and name.strip() and name not in fields:
            fields.append(name.strip())
    if isinstance(raw, dict):
        for k in raw:
            add(k)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict):
                add(item.get("field") or item.get("name") or item.get("key") or "")
    if not fields:
        fields = ["research_product", "evidence_matrix", "uncertainty",
                  "decomposition", "retrieval_coverage", "conflicts",
                  "conclusions", "research_gaps"]
    return fields


def research_question_of(case, task_text):
    for k in ("research_question", "question", "task", "title", "topic"):
        v = case.get(k)
        if isinstance(v, str) and len(v.strip()) >= 6:
            return v.strip()
    m = re.search(r"(?:研究问题|research question|问题)[:：]\s*(.+)", task_text, re.I)
    if m:
        return m.group(1).strip()
    for line in task_text.splitlines():
        line = line.strip().lstrip("# ").strip()
        if len(line) >= 10 and ("？" in line or "?" in line or "是否" in line):
            return line
    return (task_text.strip().splitlines() or ["未命名研究问题"])[0][:200]


def mojibake_score(text):
    if not text:
        return 0.0
    hits = sum(text.count(m) for m in MOJIBAKE_MARKERS)
    return hits / max(len(text), 1)


def try_repair_mojibake(text):
    """Return (text, repaired_bool). Only accept repair if it clearly helps."""
    if mojibake_score(text) < 0.002:
        return text, False
    for enc in ("latin-1", "cp1252"):
        try:
            fixed = text.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        cjk_before = len(re.findall(r"[一-鿿]", text))
        cjk_after = len(re.findall(r"[一-鿿]", fixed))
        if mojibake_score(fixed) < mojibake_score(text) and cjk_after >= cjk_before:
            return fixed, True
    return text, False


def pdf_text_layer(data):
    """Minimal FlateDecode text extraction; returns '' when no text layer."""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        chunk = m.group(1)
        try:
            dec = zlib.decompress(chunk)
        except zlib.error:
            continue
        for tm in re.finditer(rb"\((?:\\.|[^()\\])*\)\s*Tj", dec):
            s = tm.group(0)
            inner = s[1:s.rfind(b")")]
            try:
                out.append(inner.decode("utf-8", "ignore"))
            except Exception:
                pass
    return "\n".join(out)


def read_material(path):
    """Return (text, error). Never raises."""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError as exc:
        return "", f"cannot read: {exc}"
    suf = p.suffix.lower()
    if suf == ".pdf":
        text = pdf_text_layer(data)
        if text.strip():
            return text, None
        return "", "pdf has no extractable text layer"
    if suf in (".docx",):
        return "", "docx binary not parsed by stdlib path; registered unreadable"
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace"), "decoded with replacement characters"


PUB_YEAR_PATTERNS = [
    re.compile(r"(?:Published|发表于|出版|©|copyright|Year|年份)[:：\s]*((?:19|20)\d{2})", re.I),
    re.compile(r"^\s*((?:19|20)\d{2})\s*[年\-/]", re.M),
]
CITED_YEAR_RE = re.compile(r"(?:[A-Z][A-Za-z\-]+(?:\s+(?:et al\.?|等))?\s*[（(]((?:19|20)\d{2})[）)])|(?:引用|引自|cited|据)\s*[^。\n]{0,20}?((?:19|20)\d{2})")


def provenance_years(text, meta=None):
    """(publication_year or None, cited_years list). Cited years never promoted."""
    meta = meta or {}
    for k in ("year", "publication_year", "published_year", "date"):
        v = str(meta.get(k, ""))
        m = re.search(r"(19|20)\d{2}", v)
        if m:
            pub = int(m.group(0))
            break
    else:
        pub = None
        header = "\n".join(text.splitlines()[:8])
        for pat in PUB_YEAR_PATTERNS:
            m = pat.search(header)
            if m:
                pub = int(m.group(1))
                break
    cited = []
    for m in CITED_YEAR_RE.finditer(text):
        y = m.group(1) or m.group(2)
        if y and int(y) != pub and int(y) not in cited:
            cited.append(int(y))
    return pub, sorted(cited)


def token_present(term, text):
    """Boundary-aware presence: latin terms need word boundaries; CJK terms
    must not be the tail of a negated compound (不稳定 != 稳定)."""
    if not term:
        return False
    if re.fullmatch(r"[A-Za-z0-9\-]+", term):
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", text, re.I) is not None
    idx = 0
    while True:
        i = text.find(term, idx)
        if i < 0:
            return False
        before = text[i - 1] if i > 0 else ""
        if before not in ("不", "未", "非", "无"):
            return True
        idx = i + len(term)


def collect_materials(input_dir, case, case_path, task_path):
    """Scan input dir; return records with screening conclusions (no pending)."""
    skip = {Path(case_path).resolve()}
    if task_path:
        skip.add(Path(task_path).resolve())
    paths = []
    root = Path(input_dir)
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.resolve() not in skip and p.suffix.lower() in (
                    ".md", ".txt", ".json", ".csv", ".pdf", ".docx", ".text"):
                paths.append(p)
    # also honour explicit material lists in case.json
    for key in ("materials", "sources", "files", "documents"):
        v = case.get(key)
        if isinstance(v, list):
            for item in v:
                name = item if isinstance(item, str) else (item.get("path") or item.get("file") or "")
                if name:
                    cand = root / name
                    if cand.is_file() and cand not in paths:
                        paths.append(cand)
    records, seen_hash, seen_title = [], {}, {}
    for i, p in enumerate(paths, 1):
        text, err = read_material(p)
        text, repaired = try_repair_mojibake(text)
        digest = hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()[:16] if text else ""
        title = ""
        for line in text.splitlines():
            s = line.strip().lstrip("# ").strip()
            if len(s) >= 4:
                title = s[:120]
                break
        norm_title = re.sub(r"[^a-z0-9一-鿿]+", "", title.lower())
        pub, cited = provenance_years(text)
        rec = {"record_id": f"R{i}", "file": p.name, "path": str(p),
               "title": title or p.stem, "publication_year": pub,
               "cited_years": cited, "encoding_repaired": repaired,
               "mojibake_score": round(mojibake_score(text), 4),
               "sha": digest, "text": text, "read_error": err}
        if err and not text.strip():
            rec.update(disposition="unreadable", reason_code="unreadable",
                       conclusion=f"不可读：{err}；已登记，不参与证据提取。")
        elif digest and digest in seen_hash:
            rec.update(disposition="duplicate", reason_code="duplicate",
                       conclusion=f"与 {seen_hash[digest]} 内容哈希相同，判重复，不重复计数。")
        elif norm_title and norm_title in seen_title and len(norm_title) >= 8:
            rec.update(disposition="duplicate", reason_code="duplicate",
                       conclusion=f"标题与 {seen_title[norm_title]} 归一化相同，判重复。")
        else:
            rec.update(disposition="candidate", reason_code="pending_relevance",
                       conclusion="待相关性判定（本步内完成，不留待定）。")
            if digest:
                seen_hash[digest] = rec["record_id"]
            if norm_title:
                seen_title[norm_title] = rec["record_id"]
        records.append(rec)
    return records


def apply_relevance(records, key_terms):
    """Every candidate gets a final included/excluded conclusion."""
    for rec in records:
        if rec["disposition"] != "candidate":
            continue
        hits = [t for t in key_terms if token_present(t, rec["text"])]
        rec["matched_terms"] = hits
        if hits:
            rec.update(disposition="included", reason_code="included",
                       conclusion=f"纳入：边界匹配命中关键术语 {hits[:5]}。")
        else:
            rec.update(disposition="excluded", reason_code="out_of_scope",
                       conclusion="排除：无关键术语的边界匹配命中（子串命中不计）。")
    return records
