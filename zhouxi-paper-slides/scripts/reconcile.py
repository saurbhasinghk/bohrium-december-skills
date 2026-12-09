#!/usr/bin/env python3
"""Round-trip reconciliation: re-read the built .pptx and reconcile every
slide's text against the evidence ledger. Catches number drift, dropped
negative results, phantom figure references and missing source captions.
"""
import re
import zipfile
import xml.etree.ElementTree as ET

from ledger import extract_numbers, norm_num, FIG_RE, TAB_RE

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
NEG_PHRASES = ["无统计学意义", "未达显著", "无显著", "not significant",
               "no significant", "阴性", "未见显著"]


def _shape_texts(slide_xml):
    root = ET.fromstring(slide_xml)
    shapes = {}
    for sp in root.iter(P + "sp"):
        cnv = sp.find(".//" + P + "cNvPr")
        name = cnv.get("name") if cnv is not None else "?"
        texts = [t.text or "" for t in sp.iter(A + "t")]
        shapes[name] = " ".join(texts).strip()
    return shapes


def read_pptx(path):
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        names = z.namelist()
        slide_names = sorted([n for n in names
                              if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                             key=lambda n: int(re.search(r"\d+", n).group()))
        slides = []
        for sn in slide_names:
            shapes = _shape_texts(z.read(sn))
            idx = int(re.search(r"\d+", sn).group())
            notes = ""
            nn = "ppt/notesSlides/notesSlide%d.xml" % idx
            if nn in names:
                nshapes = _shape_texts(z.read(nn))
                notes = nshapes.get("Notes Placeholder", "")
            slides.append({"shapes": shapes, "notes": notes})
        for n in names:
            if n.endswith(".xml"):
                ET.fromstring(z.read(n))  # raises on malformed XML
    return {"zip_ok": bad is None, "slides": slides}


def reconcile(pptx_path, ledger, fill, constraints):
    checks = []

    def chk(name, ok, detail):
        checks.append({"check": name, "status": "PASS" if ok else "FAIL",
                       "detail": detail})

    try:
        deck = read_pptx(pptx_path)
        chk("pptx_openable", deck["zip_ok"],
            "zip testzip ok; all XML parts parse; %d slides" % len(deck["slides"]))
    except Exception as e:  # noqa: BLE001
        chk("pptx_openable", False, "cannot open pptx: %s" % e)
        return {"verdict": "FAIL", "checks": checks,
                "counts": {"pass": 0, "fail": 1}}

    slides = deck["slides"]
    budget = constraints.get("slide_budget") or constraints.get("max_slides")
    if budget:
        chk("slide_budget", len(slides) <= int(budget),
            "%d slides vs budget %s" % (len(slides), budget))

    led_nums = set()
    for k in ledger["numbers_index"]:
        v, u = k.split("|", 1)
        led_nums.add((v, u))
    led_values = {v for v, _ in led_nums}
    fig_ids = {f["id"] for f in ledger["figures"]}
    tab_ids = {t["id"] for t in ledger["tables"]}

    drift, phantom, no_source, no_evidence, notes_bad = [], [], [], [], []
    deck_text_all = []
    for i, sl in enumerate(slides, 1):
        sh = sl["shapes"]
        deck_text_all.append(" ".join(sh.values()) + " " + sl["notes"])
        if not sh.get("Title"):
            no_evidence.append("slide %d: missing title" % i)
        if i > 1 and not sh.get("Evidence"):
            no_evidence.append("slide %d: missing evidence line" % i)
        for shape_name in ("Title", "Body"):
            for n in extract_numbers(sh.get(shape_name, "")):
                v, u = n["value"], n["unit"]
                if v in ("0", "1") and not u:
                    continue
                if (v, u) not in led_nums and v not in led_values:
                    drift.append("slide %d %s: number %s%s not in ledger"
                                 % (i, shape_name, v, u))
                elif u and (v, u) not in led_nums:
                    drift.append("slide %d %s: value %s with unit %s not in ledger"
                                 % (i, shape_name, v, u))
        body_all = " ".join(sh.values())
        for m in FIG_RE.finditer(body_all):
            if "Fig. " + m.group(1) not in fig_ids:
                phantom.append("slide %d: Fig. %s not in paper" % (i, m.group(1)))
        for m in TAB_RE.finditer(body_all):
            if "Table " + m.group(1) not in tab_ids:
                phantom.append("slide %d: Table %s not in paper" % (i, m.group(1)))
        if sh.get("FigureBox"):
            if "来源" not in sh["FigureBox"] and "Source" not in sh["FigureBox"]:
                no_source.append("slide %d: figure without source caption" % i)
        notes = sl["notes"].strip()
        bullets = sh.get("Body", "")
        if not notes:
            notes_bad.append("slide %d: notes empty" % i)
        elif notes.replace(" ", "") == bullets.replace(" ", ""):
            notes_bad.append("slide %d: notes repeat slide text" % i)

    chk("numbers_match_ledger", not drift,
        "; ".join(drift) if drift else
        "every slide number reconciles with a ledger quantity")
    chk("figure_refs_resolve", not phantom,
        "; ".join(phantom) if phantom else
        "all Fig./Table references exist in the paper inventory")
    chk("figure_source_captions", not no_source,
        "; ".join(no_source) if no_source else
        "every figure/table box carries a source caption")
    chk("slide_titles_and_evidence", not no_evidence,
        "; ".join(no_evidence) if no_evidence else
        "every slide has a title; content slides carry evidence lines")
    chk("notes_present_not_repeated", not notes_bad,
        "; ".join(notes_bad) if notes_bad else
        "notes present on all slides and not a copy of slide text")

    full = "\n".join(deck_text_all)
    missing_neg = []
    for e in ledger["entries"]:
        if e["kind"] != "negative":
            continue
        keys = [n["value"] for n in e.get("numbers", []) if n["value"] not in ("0", "1")]
        hit = any(k in full for k in keys) and any(p in full for p in NEG_PHRASES)
        if not hit:
            missing_neg.append("%s (%s)" % (e["id"], e["text"][:40]))
    chk("negative_results_preserved", not missing_neg,
        "missing: " + "; ".join(missing_neg) if missing_neg else
        "%d negative result(s) present with non-significance wording"
        % sum(1 for e in ledger["entries"] if e["kind"] == "negative"))

    missing_must = []
    for e in ledger["entries"]:
        if e.get("must_include") and e["kind"] == "quantity":
            keys = [n["value"] for n in e.get("numbers", [])
                    if n["value"] not in ("0", "1")]
            if keys and not any(k in full for k in keys):
                missing_must.append(e["id"])
    chk("must_include_quantities", not missing_must,
        "missing: " + ", ".join(missing_must) if missing_must else
        "all must-include (primary endpoint) quantities appear in deck")

    POS_CLAIMS = ["显著降低", "显著改善", "显著优于", "明显改善", "显著提高",
                  "significantly improved", "significantly reduced"]
    neg_strength = []
    for i, sl in enumerate(slides, 1):
        body = sl["shapes"].get("Body", "")
        bullets = [b.strip() for b in body.split("•") if b.strip()]
        for b in bullets:
            if any(p in b for p in NEG_PHRASES):
                continue
            if not any(p in b for p in POS_CLAIMS):
                continue
            for e in ledger["entries"]:
                if e["kind"] != "negative":
                    continue
                for n in e.get("numbers", []):
                    distinctive = bool(n["unit"]) or "." in n["value"]
                    if distinctive and n["value"] in b and n["value"] not in ("0", "1"):
                        neg_strength.append(
                            "slide %d phrases negative value %s%s as a "
                            "significant finding" % (i, n["value"], n["unit"]))
    chk("negative_strength_honest", not neg_strength,
        "; ".join(neg_strength) if neg_strength else
        "negative values are never phrased as positive findings")

    npass = sum(1 for c in checks if c["status"] == "PASS")
    nfail = len(checks) - npass
    return {"verdict": "PASS" if nfail == 0 else "FAIL",
            "slides": len(slides),
            "counts": {"pass": npass, "fail": nfail,
                       "checks_total": len(checks)},
            "checks": checks}
