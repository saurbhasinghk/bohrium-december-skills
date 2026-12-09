"""Table-grid reconstruction and formula tokenization (zhouxi doc parsing).

Tables: rows are rebuilt into a cell grid with inferred column spans,
multi-level headers, header units, cross-page continuation stitching by
column signature, and negation-aware significance flags from table
footnotes. Formulas: tokenized with Greek-letter names, sub/superscript
roles, a reconstructed LaTeX-like string, and a symbol inventory.
Every cell and token carries a concluded role; nothing is left pending.
"""
import re

from ledger import (FIGURE_CAPTION, FIGURE_INREF, FORMULA_INREF, FORMULA_NUM,
                    GREEK, TABLE_CAPTION, TABLE_INREF, split_cells)

UNIT = re.compile(r"[（(]([^）)]{1,20})[）)]\s*$")
NUMERIC = re.compile(r"^[-+±]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?$")
SIG_NEG = ("不显著", "无显著", "未达显著", "not significant", "no significant",
           "n.s.", "ns）", "p>0.05", "p > 0.05", "P>0.05")
SIG_POS = ("显著", "significant", "p<0.05", "p < 0.05", "P<0.05", "p<0.01")
SUB_CHARS = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5",
             "₆": "6", "₇": "7", "₈": "8", "₉": "9", "ₐ": "a", "ₑ": "e",
             "ₓ": "x", "ₙ": "n", "ₘ": "m"}
SUP_CHARS = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
             "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-"}


def _is_numeric(cell):
    return bool(NUMERIC.match(cell.strip()))


def _row_cells(line):
    return split_cells(line["text"])


def _column_signature(rows):
    widths = [len(r) for r in rows if r]
    return max(widths) if widths else 0


def _infer_spans(rows, ncols):
    """Return grid cells with colspan inference.

    Text-mode rule (stated, auditable): in a row shorter than the column
    count, a cell whose text length exceeds twice the median cell length
    of full rows spans the missing columns; otherwise missing trailing
    cells are emitted as concluded empty cells (never invented text).
    """
    full = [r for r in rows if len(r) == ncols]
    lengths = sorted(len(c) for r in full for c in r) if full else []
    median_len = lengths[len(lengths) // 2] if lengths else 8
    grid = []
    for r_i, row in enumerate(rows):
        cells = []
        col = 0
        missing = ncols - len(row)
        for c_i, text in enumerate(row):
            span = 1
            if missing > 0 and len(text) > 2 * max(median_len, 1):
                span = 1 + missing
                missing = 0
            cells.append({"row": r_i, "col": col, "rowspan": 1, "colspan": span,
                          "text": text, "verbatim": text,
                          "conclusion": "span_inferred" if span > 1 else "cell"})
            col += span
        while col < ncols:
            cells.append({"row": r_i, "col": col, "rowspan": 1, "colspan": 1,
                          "text": "", "verbatim": "",
                          "conclusion": "empty_in_source_row"})
            col += 1
        grid.append(cells)
    return grid


def expand_row(cells, ncols):
    """Expand a grid row to one entry per column (spanned-over = '')."""
    out = [""] * ncols
    for cell in cells:
        if cell["col"] < ncols:
            out[cell["col"]] = cell["text"]
    return out


def _header_levels(grid, raw_rows):
    """Leading rows with no numeric cell are header rows; >1 => multi-level."""
    levels = 0
    for row in raw_rows:
        if row and not any(_is_numeric(c) for c in row):
            levels += 1
        else:
            break
    if levels == 0 and raw_rows:
        levels = 1
    return levels


def _significance_flags(note_lines):
    flags = []
    for l in note_lines:
        t = l["text"]
        # clause-level polarity: one note may state both polarities for
        # different metrics; negation is checked first within each clause
        # because "不显著" contains "显著" as a substring.
        for clause in re.split(r"[，；。;,]", t):
            clause = clause.strip()
            if not clause:
                continue
            low = clause.lower()
            if any(s in clause or s in low for s in SIG_NEG):
                flags.append({"polarity": "not_significant", "verbatim": clause,
                              "anchor": l["anchor"]})
            elif any(s in clause or s in low for s in SIG_POS):
                flags.append({"polarity": "significant", "verbatim": clause,
                              "anchor": l["anchor"]})
    return flags


def build_tables(ordered):
    tables = []
    by_number = {}
    i = 0
    while i < len(ordered):
        l = ordered[i]
        if l["verdict"] != "table_caption":
            i += 1
            continue
        m = TABLE_CAPTION.match(l["text"])
        number = int(m.group(1))
        caption = m.group(2).strip()
        continued = "续" in l["text"] or "continued" in l["text"].lower()
        rows, row_lines, notes = [], [], []
        j = i + 1
        while j < len(ordered):
            nxt = ordered[j]
            if nxt["verdict"] == "table_row":
                rows.append(_row_cells(nxt))
                row_lines.append(nxt)
                j += 1
            elif nxt["verdict"] == "footnote" and rows:
                notes.append(nxt)
                j += 1
            else:
                break
        ncols = _column_signature(rows)
        grid = _infer_spans(rows, ncols) if rows else []
        for r_i, cells in enumerate(grid):
            for cell in cells:
                cell["anchor"] = row_lines[r_i]["anchor"] if r_i < len(row_lines) else l["anchor"]
                cell["line_id"] = row_lines[r_i]["id"] if r_i < len(row_lines) else None
        levels = _header_levels(grid, rows)
        headers = [[c["text"] for c in grid[r]] for r in range(min(levels, len(grid)))]
        units = {}
        if headers:
            for h in headers[-1]:
                um = UNIT.search(h)
                if um:
                    units[h] = um.group(1)
        data_rows = [expand_row(grid[r], ncols) for r in range(levels, len(grid))]
        entry = {
            "id": "T%d" % number, "number": number, "caption": caption,
            "continued_from": number if continued else None,
            "columns": headers[-1] if headers else [],
            "header_levels": headers, "rows": data_rows, "grid": grid,
            "units": units,
            "notes": [n["text"] for n in notes],
            "significance_flags": _significance_flags(notes),
            "anchor": l["anchor"],
            "conclusion": "rows_extracted" if rows else "caption_only_no_rows_in_source",
        }
        if continued and number in by_number:
            base = by_number[number]
            sig_ok = _column_signature(rows) == len(base["columns"]) or not base["columns"]
            base["rows"].extend(data_rows)
            base["grid"].extend(grid)
            base["continued_pages"] = base.get("continued_pages", []) + [l["page"]]
            base["stitch_conclusion"] = ("stitched_column_signature_match" if sig_ok
                                         else "stitched_with_signature_mismatch_flagged")
            base["significance_flags"].extend(entry["significance_flags"])
        else:
            tables.append(entry)
            by_number[number] = entry
        i = j
    for t in tables:
        refs = []
        for l in ordered:
            if l["verdict"] == "body":
                for m in TABLE_INREF.finditer(l["text"]):
                    if int(m.group(1)) == t["number"]:
                        refs.append({"anchor": l["anchor"], "line_id": l["id"]})
        t["in_text_refs"] = refs
    return tables


def build_figures(ordered):
    figures = []
    for l in ordered:
        if l["verdict"] != "figure_caption":
            continue
        m = FIGURE_CAPTION.match(l["text"])
        number = int(m.group(1))
        refs = []
        for b in ordered:
            if b["verdict"] == "body":
                for rm in FIGURE_INREF.finditer(b["text"]):
                    if int(rm.group(1)) == number:
                        refs.append({"anchor": b["anchor"], "line_id": b["id"]})
        figures.append({"id": "F%d" % number, "number": number,
                        "caption": m.group(2).strip(), "in_text_refs": refs,
                        "anchor": l["anchor"],
                        "conclusion": "caption_linked" if refs else "caption_without_in_text_ref"})
    return figures


def tokenize_formula(text):
    """Tokenize a formula line, preserving Greek letters and scripts."""
    body = FORMULA_NUM.sub("", text).strip()
    tokens = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch in GREEK:
            tokens.append({"text": ch, "role": "greek", "name": GREEK[ch]})
            i += 1
        elif ch in SUB_CHARS:
            j = i
            sub = ""
            while j < len(body) and body[j] in SUB_CHARS:
                sub += SUB_CHARS[body[j]]
                j += 1
            tokens.append({"text": sub, "role": "subscript"})
            i = j
        elif ch in SUP_CHARS:
            j = i
            sup = ""
            while j < len(body) and body[j] in SUP_CHARS:
                sup += SUP_CHARS[body[j]]
                j += 1
            tokens.append({"text": sup, "role": "superscript"})
            i = j
        elif ch == "_" and i + 1 < len(body):
            m = re.match(r"_\{?([A-Za-z0-9]+)\}?", body[i:])
            if m:
                tokens.append({"text": m.group(1), "role": "subscript"})
                i += m.end()
            else:
                i += 1
        elif ch == "^" and i + 1 < len(body):
            m = re.match(r"\^\{?([A-Za-z0-9+\-]+)\}?", body[i:])
            if m:
                tokens.append({"text": m.group(1), "role": "superscript"})
                i += m.end()
            else:
                i += 1
        elif ch.isspace():
            i += 1
        elif ch in "=<>≤≥±×÷∑∫√∞∂∇∈∝≈≠→←·−+-/()[]":
            tokens.append({"text": ch, "role": "operator"})
            i += 1
        elif ch.isdigit():
            m = re.match(r"\d+(?:\.\d+)?", body[i:])
            tokens.append({"text": m.group(0), "role": "number"})
            i += m.end()
        elif ch == ".":
            tokens.append({"text": ch, "role": "operator"})
            i += 1
        elif ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            m = re.match(r"[A-Za-z]+", body[i:])
            word = m.group(0)
            if word.lower() in ("alpha", "beta", "gamma", "delta", "lambda",
                                "mu", "theta", "pi", "sigma", "phi", "epsilon"):
                tokens.append({"text": word, "role": "greek", "name": word.lower()})
            elif len(word) == 1:
                tokens.append({"text": word, "role": "variable"})
            else:
                tokens.append({"text": word, "role": "function"})
            i += m.end()
        elif "\u4e00" <= ch <= "\u9fff":
            tokens.append({"text": ch, "role": "text"})
            i += 1
        else:
            tokens.append({"text": ch, "role": "symbol"})
            i += 1
    latex = ""
    for tok in tokens:
        if tok["role"] == "greek":
            latex += "\\" + tok.get("name", tok["text"]) + " "
        elif tok["role"] == "subscript":
            latex += "_{" + tok["text"] + "}"
        elif tok["role"] == "superscript":
            latex += "^{" + tok["text"] + "}"
        elif tok["role"] == "operator":
            latex += " " + tok["text"] + " "
        else:
            latex += tok["text"]
    symbols = sorted({tok["text"] for tok in tokens
                      if tok["role"] in ("greek", "symbol")})
    return {"verbatim": text, "body": body, "tokens": tokens,
            "latex_like": latex.strip(), "symbols": symbols}


def build_formulas(ordered):
    formulas = []
    for l in ordered:
        if l["verdict"] != "formula":
            continue
        m = FORMULA_NUM.search(l["text"])
        number = int(m.group(1)) if m else None
        parsed = tokenize_formula(l["text"])
        refs = []
        if number is not None:
            for b in ordered:
                if b["verdict"] == "body":
                    for rm in FORMULA_INREF.finditer(b["text"]):
                        if int(rm.group(1)) == number:
                            refs.append({"anchor": b["anchor"], "line_id": b["id"]})
        formulas.append({"id": "E%s" % (number if number is not None else len(formulas) + 1),
                         "number": number, "anchor": l["anchor"],
                         "in_text_refs": refs,
                         "conclusion": "tokenized_with_number" if number is not None
                         else "tokenized_unnumbered", **parsed})
    return formulas
