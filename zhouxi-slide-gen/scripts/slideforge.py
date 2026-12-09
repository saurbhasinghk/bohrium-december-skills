#!/usr/bin/env python3
"""slideforge — ledger-driven academic deck builder with round-trip proof.

Route (deliberately unlike a spec-then-validate pipeline):
  1. `auto` mines the input materials into a flat evidence ledger
     (work/ledger.txt) and immediately builds a contract-complete
     provisional deck, so a timed-out run still leaves real artifacts.
  2. The agent edits exactly ONE flat file — the ledger. Each SLIDE
     row carries title, bullets, caption, evidence anchor, speaker
     notes, minutes, and a verdict (keep / backup / drop). No row
     may sit in an undecided bucket.
  3. `build` compiles the ledger into a real .pptx with a hand-written
     OOXML writer (stdlib zipfile only), renders per-slide SVG
     previews, and prints MISSING lines for anything incomplete.
  4. `verify` re-reads the produced .pptx from its XML parts and
     proves, slide by slide, that titles / bullets / captions match
     the ledger and that every number on a slide exists verbatim in
     the source materials (the anti-drift gate). Only verify may
     exit non-zero.
  5. `edit` loads an existing .pptx back into the slide model,
     applies OP rows from the ledger (add / delete / retitle /
     replace bullets / set caption), rewrites the deck, keeps the
     original as a rollback point, and emits a per-slide diff.

Stdlib only. No python-pptx required.
"""
import argparse
import json
import math
import os
import re
import shutil
import sys
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xesc

# ---------------------------------------------------------------- ledger

VERDICTS = {"keep", "backup", "drop"}
NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")
FIG_RE = re.compile(r"(图|表|Figure|Fig\.?|Table)\s*(\d+)", re.I)
LIMIT_HINTS = ("限制", "局限", "不足", "limitation", "however", "caveat")
METHOD_HINTS = ("方法", "制备", "实验", "采用", "method", "procedure", "synthes")

DEFAULT_TEMPLATE = {
    "font": "Microsoft YaHei", "title_pt": 28, "body_pt": 18,
    "caption_pt": 11, "fg": "#1A1A1A", "bg": "#FFFFFF",
    "accent": "#0B5394", "footer": "zhouxi-slide-gen",
}


def parse_ledger(path):
    """Return (template, slides, ops). Slides keep file order."""
    template = dict(DEFAULT_TEMPLATE)
    slides, ops = [], []
    if not path or not os.path.isfile(path):
        return template, slides, ops
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split("|")]
            tag = parts[0].upper()
            if tag == "TEMPLATE":
                for kv in parts[1:]:
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        template[k.strip()] = v.strip()
                for k in ("title_pt", "body_pt", "caption_pt"):
                    try:
                        template[k] = int(template[k])
                    except (ValueError, TypeError):
                        template[k] = DEFAULT_TEMPLATE[k]
            elif tag == "SLIDE":
                while len(parts) < 11:
                    parts.append("")
                bullets = [b.strip() for b in parts[4].split(";;") if b.strip()]
                try:
                    minutes = float(parts[9] or 0)
                except ValueError:
                    minutes = 0.0
                slides.append({
                    "n": parts[1], "role": parts[2] or "content",
                    "title": parts[3], "bullets": bullets,
                    "caption": parts[5], "evidence": parts[6],
                    "notes": parts[7], "minutes": minutes,
                    "verdict": (parts[10] or "keep").lower(),
                    "source": parts[8],
                })
            elif tag == "OP":
                ops.append(parts[1:])
    return template, slides, ops


def deck_slides(slides):
    """Slides that enter the deck: keep first, then backup. drop excluded."""
    keep = [s for s in slides if s["verdict"] == "keep"]
    backup = [s for s in slides if s["verdict"] == "backup"]
    return keep + backup


# ---------------------------------------------------------------- corpus

def read_case(case_path):
    case_id, contract = "", {}
    if case_path and os.path.isfile(case_path):
        try:
            with open(case_path, encoding="utf-8") as fh:
                data = json.load(fh)
            case_id = str(data.get("case_id") or data.get("id") or "")
            contract = data.get("output_contract") or {}
        except (ValueError, OSError):
            pass
    return case_id, contract


def scan_materials(input_dir):
    """Return (corpus_text, files). Corpus = all readable text materials."""
    files, chunks = [], []
    if input_dir and os.path.isdir(input_dir):
        for root, _dirs, names in os.walk(input_dir):
            for name in sorted(names):
                if name in ("case.json", "task.md"):
                    continue
                if name.lower().endswith((".txt", ".md", ".csv", ".tsv", ".json")):
                    p = os.path.join(root, name)
                    try:
                        with open(p, encoding="utf-8", errors="replace") as fh:
                            txt = fh.read()
                    except OSError:
                        continue
                    files.append(p)
                    chunks.append(txt)
    return "\n".join(chunks), files


def corpus_numbers(corpus):
    return set(NUM_RE.findall(corpus))


def mine_ledger(corpus, task_text):
    """Build a provisional ledger from mined evidence sentences."""
    sentences = [s.strip() for s in re.split(r"(?<=[。！？.!?])\s+|\n+", corpus)
                 if len(s.strip()) >= 8]
    numbered = [s for s in sentences if NUM_RE.search(s)]
    methods = [s for s in sentences if any(h in s.lower() for h in METHOD_HINTS)]
    limits = [s for s in sentences if any(h in s.lower() for h in LIMIT_HINTS)]
    figs = sorted({m.group(0) for m in FIG_RE.finditer(corpus)})
    rows = []
    rows.append(("title", "学术汇报（自动骨架，待 Agent 改写标题）",
                 ["主线：问题 → 方法 → 结果 → 限制"], "", "材料全文", "开场说明研究问题与汇报结构。", 0.5))
    if methods:
        rows.append(("method", "方法要点（源自材料）",
                     [m[:90] for m in methods[:4]], "", "方法段落", "只讲判断结果所需的方法细节。", 1.5))
    for i in range(0, len(numbered), 3):
        grp = numbered[i:i + 3]
        cap = ""
        m = FIG_RE.search(" ".join(grp))
        if m:
            cap = f"{m.group(0)}：见材料原文图注"
        rows.append(("result", "结果证据（数字逐字源自材料）",
                     [g[:110] for g in grp], cap, "结果段落/数据表",
                     "逐条念出数字与其来源定位。", 1.5))
    if limits:
        rows.append(("limits", "限制与适用边界", [l[:90] for l in limits[:3]],
                     "", "讨论/限制段落", "如实说明限制，不夸大结论。", 1.0))
    rows.append(("closing", "结论与下一步",
                 ["结论以材料证据为准，未覆盖项列入 uncertainties"], "",
                 "全文归纳", "收束主线并给出下一步。", 0.5))
    lines = ["# slideforge ledger — Agent 只改本文件。SLIDE|n|role|title|bullets(;;分隔)|caption|evidence|notes|source|minutes|verdict(keep/backup/drop)"]
    lines.append("TEMPLATE|font=Microsoft YaHei|title_pt=28|body_pt=18|caption_pt=11|fg=#1A1A1A|bg=#FFFFFF|accent=#0B5394|footer=zhouxi-slide-gen")
    for i, (role, title, bullets, cap, ev, notes, mins) in enumerate(rows, 1):
        lines.append("SLIDE|{}|{}|{}|{}|{}|{}|{}|materials|{}|keep".format(
            i, role, title, ";;".join(bullets), cap, ev, notes, mins))
    if figs:
        lines.append("# 材料中检出的图表引用: " + ", ".join(figs))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- OOXML write

NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
EMU_IN = 914400
SLIDE_W, SLIDE_H = 12192000, 6858000  # 13.333 x 7.5 in (16:9)


def _txbody(paras, sz_pt, bold=False, color="1A1A1A", font="Microsoft YaHei"):
    out = ['<p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr><a:lstStyle/>']
    for text in paras:
        b = ' b="1"' if bold else ""
        out.append(
            f'<a:p><a:r><a:rPr lang="zh-CN" sz="{int(sz_pt * 100)}"{b}>'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
            f'<a:latin typeface="{xesc(font)}"/><a:ea typeface="{xesc(font)}"/>'
            f'</a:rPr><a:t>{xesc(text)}</a:t></a:r></a:p>')
    out.append("</p:txBody>")
    return "".join(out)


def _shape(sid, name, x, y, cx, cy, paras, sz_pt, bold=False, color="1A1A1A", font="Microsoft YaHei"):
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{xesc(name)}"/><p:cNvSpPr/>'
            f'<p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{x}" y="{y}"/>'
            f'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            + _txbody(paras, sz_pt, bold, color, font) + "</p:sp>")


def _slide_xml(slide, template, idx, total):
    font = str(template["font"])
    fg = str(template["fg"]).lstrip("#")
    accent = str(template["accent"]).lstrip("#")
    shapes = [
        _shape(2, "Title", 457200, 274638, 11277600, 914400,
               [slide["title"] or "(无标题)"], template["title_pt"], True, accent, font),
        _shape(3, "Body", 457200, 1371600, 11277600, 4114800,
               slide["bullets"] or ["(无要点)"], template["body_pt"], False, fg, font),
    ]
    if slide["caption"]:
        shapes.append(_shape(4, "Caption", 457200, 5669280, 11277600, 457200,
                             [slide["caption"]], template["caption_pt"], False, fg, font))
    shapes.append(_shape(5, "Footer", 457200, 6309360, 11277600, 274638,
                         [f'{template["footer"]} · {idx}/{total}'], 10, False, "808080", font))
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<p:sld {NS}><p:cSld><p:spTree>'
            f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + "".join(shapes) + "</p:spTree></p:cSld></p:sld>")


def _notes_xml(slide, template):
    font = str(template["font"])
    fg = str(template["fg"]).lstrip("#")
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<p:notes {NS}><p:cSld><p:spTree>'
            f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + _shape(2, "NotesText", 685800, 1371600, 6858000, 4114800,
                     [slide["notes"] or "(无讲稿)"], 14, False, fg, font)
            + "</p:spTree></p:cSld></p:notes>")


THEME_XML = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="slideforge"><a:themeElements><a:clrScheme name="sf"><a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1F3864"/></a:dk2><a:lt2><a:srgbClr val="D9E2F3"/></a:lt2><a:accent1><a:srgbClr val="0B5394"/></a:accent1><a:accent2><a:srgbClr val="ED7D31"/></a:accent2><a:accent3><a:srgbClr val="A5A5A5"/></a:accent3><a:accent4><a:srgbClr val="FFC000"/></a:accent4><a:accent5><a:srgbClr val="5B9BD5"/></a:accent5><a:accent6><a:srgbClr val="70AD47"/></a:accent6><a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink></a:clrScheme><a:fontScheme name="sf"><a:majorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface=""/></a:majorFont><a:minorFont><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface=""/></a:minorFont></a:fontScheme><a:fmtScheme name="sf"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>'''

MASTER_XML = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster {NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst><p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>'''

LAYOUT_XML = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout {NS} type="blank" preserve="1"><p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'''

NOTES_MASTER_XML = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:notesMaster {NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>'''

REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'


def _rels(items):
    body = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{tg}"/>' for i, t, tg in items)
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="{PKG_REL}">{body}</Relationships>')


def write_pptx(path, slides, template):
    n = len(slides)
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
          '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
          '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
          '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>'
          '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>']
    for i in range(1, n + 1):
        ct.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        ct.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
    ct.append("</Types>")
    sld_ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{10 + i}"/>' for i in range(1, n + 1))
    pres = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:presentation {NS}>'
            f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f'<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst>'
            f'<p:sldIdLst>{sld_ids}</p:sldIdLst>'
            f'<p:sldSz cx="{SLIDE_W}" cy="{SLIDE_H}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    pres_rels = [("rId1", f"{REL}/slideMaster", "slideMasters/slideMaster1.xml"),
                 ("rId2", f"{REL}/notesMaster", "notesMasters/notesMaster1.xml")]
    pres_rels += [(f"rId{10 + i}", f"{REL}/slide", f"slides/slide{i}.xml") for i in range(1, n + 1)]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", _rels([("rId1", f"{REL}/officeDocument", "ppt/presentation.xml")]))
        z.writestr("ppt/presentation.xml", pres)
        z.writestr("ppt/_rels/presentation.xml.rels", _rels(pres_rels))
        z.writestr("ppt/slideMasters/slideMaster1.xml", MASTER_XML)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels",
                   _rels([("rId1", f"{REL}/slideLayout", "../slideLayouts/slideLayout1.xml"),
                          ("rId2", f"{REL}/theme", "../theme/theme1.xml")]))
        z.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT_XML)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels",
                   _rels([("rId1", f"{REL}/slideMaster", "../slideMasters/slideMaster1.xml")]))
        z.writestr("ppt/notesMasters/notesMaster1.xml", NOTES_MASTER_XML)
        z.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels",
                   _rels([("rId1", f"{REL}/theme", "../theme/theme1.xml")]))
        z.writestr("ppt/theme/theme1.xml", THEME_XML)
        for i, s in enumerate(slides, 1):
            z.writestr(f"ppt/slides/slide{i}.xml", _slide_xml(s, template, i, n))
            z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels",
                       _rels([("rId1", f"{REL}/slideLayout", "../slideLayouts/slideLayout1.xml"),
                              ("rId2", f"{REL}/notesSlide", f"../notesSlides/notesSlide{i}.xml")]))
            z.writestr(f"ppt/notesSlides/notesSlide{i}.xml", _notes_xml(s, template))
            z.writestr(f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels",
                       _rels([("rId1", f"{REL}/notesMaster", "../notesMasters/notesMaster1.xml"),
                              ("rId2", f"{REL}/slide", f"../slides/slide{i}.xml")]))


# ---------------------------------------------------------------- OOXML read

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _rel_map(z, part):
    d = os.path.dirname(part)
    rels_part = f"{d}/_rels/{os.path.basename(part)}.rels" if d else f"_rels/{os.path.basename(part)}.rels"
    out = {}
    if rels_part in z.namelist():
        root = ET.fromstring(z.read(rels_part))
        for el in root.findall(f"{PR}Relationship"):
            out[el.get("Id")] = el.get("Target")
    return out


def _norm_target(base_dir, target):
    if target.startswith("/"):
        return target.lstrip("/")
    return os.path.normpath(os.path.join(base_dir, target)).replace(os.sep, "/")


def _shape_texts(xml_bytes):
    """{shape_name: [paragraph texts]}"""
    root = ET.fromstring(xml_bytes)
    out = {}
    for sp in root.iter(f"{P}sp"):
        cnv = sp.find(f".//{P}cNvPr")
        name = cnv.get("name") if cnv is not None else ""
        paras = []
        for p in sp.iter(f"{A}p"):
            paras.append("".join(t.text or "" for t in p.iter(f"{A}t")))
        out.setdefault(name, []).extend([t for t in paras if t != ""])
    return out


def read_pptx(path):
    """Return (slides_model, problems). Model: title/bullets/caption/notes."""
    problems = []
    slides = []
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        return [], [f"pptx not openable as zip: {e}"]
    bad = z.testzip()
    if bad:
        problems.append(f"zip member corrupt: {bad}")
    for name in z.namelist():
        if name.endswith(".xml") or name.endswith(".rels"):
            try:
                ET.fromstring(z.read(name))
            except ET.ParseError as e:
                problems.append(f"XML parse failure {name}: {e}")
    if "ppt/presentation.xml" not in z.namelist():
        return [], problems + ["ppt/presentation.xml missing"]
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    rels = _rel_map(z, "ppt/presentation.xml")
    order = []
    for sld in pres.iter(f"{P}sldId"):
        rid = sld.get(f"{R}id")
        if rid in rels:
            order.append(_norm_target("ppt", rels[rid]))
    if not order:
        order = sorted([n for n in z.namelist()
                        if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                       key=lambda s: int(re.search(r"(\d+)", s).group(1)))
    for part in order:
        texts = _shape_texts(z.read(part))
        title = " ".join(texts.get("Title", []))
        bullets = texts.get("Body", [])
        if not title and not bullets:
            allp = [t for v in texts.values() for t in v]
            title = allp[0] if allp else ""
            bullets = allp[1:] if len(allp) > 1 else []
        caption = " ".join(texts.get("Caption", []))
        notes = ""
        srels = _rel_map(z, part)
        for rid, tgt in srels.items():
            if "notesSlide" in tgt:
                npart = _norm_target(os.path.dirname(part), tgt)
                if npart in z.namelist():
                    nt = _shape_texts(z.read(npart))
                    notes = " ".join(nt.get("NotesText", []) or
                                     [t for v in nt.values() for t in v])
        slides.append({"title": title, "bullets": bullets,
                       "caption": caption, "notes": notes})
    return slides, problems


# ---------------------------------------------------------------- previews

def _wrap(text, width):
    lines, cur = [], ""
    for ch in text:
        cur += ch
        if len(cur) >= width:
            lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    return lines or [""]


def write_preview_svg(path, slide, template, idx, total):
    fg = template["fg"]; bg = template["bg"]; accent = template["accent"]
    font = xesc(str(template["font"]))
    y = 70
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540">',
             f'<rect width="960" height="540" fill="{bg}"/>']
    for ln in _wrap(slide["title"], 34):
        parts.append(f'<text x="36" y="{y}" font-family="{font}" font-size="26" font-weight="bold" fill="{accent}">{xesc(ln)}</text>')
        y += 34
    y += 14
    for b in slide["bullets"]:
        for j, ln in enumerate(_wrap(b, 52)):
            prefix = "• " if j == 0 else "  "
            parts.append(f'<text x="36" y="{y}" font-family="{font}" font-size="16" fill="{fg}">{xesc(prefix + ln)}</text>')
            y += 24
        y += 6
    if slide["caption"]:
        parts.append(f'<text x="36" y="486" font-family="{font}" font-size="12" fill="{fg}">{xesc(slide["caption"])}</text>')
    parts.append(f'<text x="36" y="520" font-family="{font}" font-size="10" fill="#808080">{xesc(str(template["footer"]))} · {idx}/{total}</text>')
    parts.append("</svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts))


# ---------------------------------------------------------------- checks

def luminance(hex_color):
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    vals = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        vals.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast(fg, bg):
    l1, l2 = luminance(fg), luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def ledger_missing(slides):
    missing = []
    for s in slides:
        tag = f"slide {s['n'] or '?'}"
        if s["verdict"] not in VERDICTS:
            missing.append(f"MISSING {tag}: verdict '{s['verdict']}' not in keep/backup/drop (undecided bucket forbidden)")
        if s["verdict"] == "drop":
            continue
        if not s["title"]:
            missing.append(f"MISSING {tag}: assertion title")
        if not s["bullets"]:
            missing.append(f"MISSING {tag}: bullets")
        if len(s["bullets"]) > 6:
            missing.append(f"MISSING {tag}: bullet count {len(s['bullets'])} exceeds 6 — split the slide")
        if not s["evidence"]:
            missing.append(f"MISSING {tag}: evidence anchor")
        if not s["notes"]:
            missing.append(f"MISSING {tag}: speaker notes")
        if s["role"] in ("figure", "result") and FIG_RE.search(" ".join(s["bullets"])) and not s["caption"]:
            missing.append(f"MISSING {tag}: figure caption")
    return missing


def verify_deck(pptx_path, ledger_slides, corpus, template):
    """Round-trip proof. Returns (ok, report_dict)."""
    model, problems = read_pptx(pptx_path)
    errors = list(problems)
    warnings = []
    expected = deck_slides(ledger_slides) if ledger_slides else []
    if expected and len(model) != len(expected):
        errors.append(f"slide count: pptx has {len(model)}, ledger deck rows {len(expected)}")
    nums = corpus_numbers(corpus)
    per_slide = []
    for i, m in enumerate(model):
        entry = {"slide": i + 1, "title": m["title"], "checks": []}
        if i < len(expected):
            e = expected[i]
            if m["title"] != e["title"]:
                errors.append(f"slide {i+1}: title drift pptx='{m['title']}' ledger='{e['title']}'")
            else:
                entry["checks"].append("title matches ledger")
            if m["bullets"] != e["bullets"]:
                errors.append(f"slide {i+1}: bullets drift pptx={m['bullets']} ledger={e['bullets']}")
            else:
                entry["checks"].append("bullets match ledger")
            if (m["caption"] or "") != (e["caption"] or ""):
                errors.append(f"slide {i+1}: caption drift pptx='{m['caption']}' ledger='{e['caption']}'")
            elif e["caption"]:
                entry["checks"].append("caption matches ledger")
            if not m["notes"]:
                errors.append(f"slide {i+1}: speaker notes missing in pptx")
            else:
                entry["checks"].append("notes present")
        slide_text = " ".join([m["title"]] + m["bullets"] + [m["caption"]])
        for tok in NUM_RE.findall(slide_text):
            if corpus and tok not in nums and tok.rstrip("%") not in nums:
                errors.append(f"slide {i+1}: number '{tok}' not found verbatim in source materials (drift)")
        entry["checks"].append("numbers traced to corpus" if not any(
            f"slide {i+1}: number" in e for e in errors) else "number drift found")
        per_slide.append(entry)
    cr = contrast(str(template["fg"]), str(template["bg"]))
    if cr < 4.5:
        errors.append(f"contrast {template['fg']} on {template['bg']} = {cr:.2f}:1 below 4.5:1")
    if int(template["body_pt"]) < 14:
        warnings.append(f"body font {template['body_pt']}pt below 14pt floor")
    report = {"pptx": pptx_path, "slides": len(model), "contrast_fg_bg": round(cr, 2),
              "errors": errors, "warnings": warnings, "per_slide": per_slide,
              "verdict": "FAIL" if errors else "PASS"}
    return (not errors), report


# ---------------------------------------------------------------- artifacts

def assemble(out_dir, work_dir, case_id, template, slides, corpus, files,
             change_lines, status="completed", uncertainties=None):
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    deck = deck_slides(slides)
    pptx_path = os.path.join(out_dir, "deck.pptx")
    write_pptx(pptx_path, deck, template)
    prev_dir = os.path.join(out_dir, "previews")
    os.makedirs(prev_dir, exist_ok=True)
    previews = []
    for i, s in enumerate(deck, 1):
        p = os.path.join(prev_dir, f"slide-{i:02d}.svg")
        write_preview_svg(p, s, template, i, len(deck))
        previews.append(os.path.relpath(p, out_dir))
    ev_entries = []
    ev_md = ["# 页级证据映射 (page-level evidence map)", ""]
    for i, s in enumerate(deck, 1):
        ev_entries.append({"slide": i, "role": s["role"], "title": s["title"],
                           "evidence": s["evidence"], "source": s["source"],
                           "numbers": sorted(set(NUM_RE.findall(
                               " ".join([s["title"]] + s["bullets"] + [s["caption"]])))),
                           "verdict": s["verdict"]})
        ev_md.append(f"- Slide {i} [{s['role']}] {s['title']} — evidence: {s['evidence']} (source: {s['source']})")
    dropped = [s for s in slides if s["verdict"] == "drop"]
    for s in dropped:
        ev_md.append(f"- DROPPED ledger row {s['n']}: {s['title']} — excluded from deck by verdict=drop")
    with open(os.path.join(out_dir, "evidence_map.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(ev_md) + "\n")
    with open(os.path.join(out_dir, "evidence_map.json"), "w", encoding="utf-8") as fh:
        json.dump(ev_entries, fh, ensure_ascii=False, indent=1)
    notes_md = ["# Speaker notes", ""]
    total_min = 0.0
    for i, s in enumerate(deck, 1):
        total_min += s["minutes"]
        notes_md.append(f"## Slide {i}: {s['title']} ({s['minutes']} min)")
        notes_md.append(s["notes"])
        notes_md.append("")
    notes_md.append(f"Total planned talk time: {total_min} min")
    with open(os.path.join(out_dir, "speaker_notes.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(notes_md) + "\n")
    ok, report = verify_deck(pptx_path, slides, corpus, template)
    change_lines = change_lines + [f"- round-trip verify: {report['verdict']}"] + \
        [f"  - verify error: {e}" for e in report["errors"]]
    with open(os.path.join(out_dir, "change_log.md"), "w", encoding="utf-8") as fh:
        fh.write("# Change log / version record\n\n" + "\n".join(change_lines) + "\n")
    with open(os.path.join(out_dir, "deck_check_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    result = {
        "case_id": case_id,
        "status": status if ok else "partial",
        "可编辑演示文件": {
            "path": "deck.pptx", "format": "pptx (OOXML, hand-written by slideforge, stdlib zipfile)",
            "slides": len(deck),
            "slide_roles": [s["role"] for s in deck],
            "speaker_notes": "speaker_notes.md (also embedded as pptx notesSlides)",
            "previews": previews,
            "round_trip_verify": report["verdict"],
        },
        "页级证据映射": {
            "path": "evidence_map.md", "machine_readable": "evidence_map.json",
            "entries": ev_entries,
            "rule": "every number on a slide must appear verbatim in the source materials; verify enforces it",
        },
        "渲染与版本记录": {
            "source_files": files,
            "export_files": ["deck.pptx"] + previews,
            "fonts_template": {k: template[k] for k in
                               ("font", "title_pt", "body_pt", "caption_pt", "fg", "bg", "accent", "footer")},
            "contrast_fg_bg": report["contrast_fg_bg"],
            "change_log": "change_log.md",
            "check_report": "deck_check_report.json",
            "render_note": "SVG previews rendered from the slide model by slideforge; PDF export requires a runtime renderer (LibreOffice/PowerPoint) — not claimed when absent.",
        },
        "sources": files,
        "uncertainties": uncertainties or [],
        "verify_errors": report["errors"],
    }
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    return pptx_path, ok, report, result


def guard_mispointed(input_dir, out_dir, files):
    """Refuse to overwrite good outputs when the input dir looks wrong."""
    pptx = os.path.join(out_dir, "deck.pptx")
    if not files and os.path.isfile(pptx) and os.path.getsize(pptx) > 0:
        print("GUARD: input dir yielded no materials but a good deck.pptx already "
              "exists in --out; refusing to overwrite it. Check --input-dir.")
        return True
    return False


# ---------------------------------------------------------------- edit ops

def apply_ops(model, ops):
    """model: list of slide dicts (title/bullets/caption/notes + extras)."""
    changes = []
    for op in ops:
        if not op:
            continue
        kind = op[0].lower()
        if kind == "delete_slide" and len(op) >= 2:
            n = int(op[1])
            if 1 <= n <= len(model):
                gone = model.pop(n - 1)
                changes.append(f"delete_slide {n}: removed '{gone['title']}'")
        elif kind == "retitle" and len(op) >= 3:
            n = int(op[1])
            if 1 <= n <= len(model):
                changes.append(f"retitle {n}: '{model[n-1]['title']}' -> '{op[2]}'")
                model[n - 1]["title"] = op[2]
        elif kind == "replace_bullets" and len(op) >= 3:
            n = int(op[1])
            if 1 <= n <= len(model):
                new = [b.strip() for b in op[2].split(";;") if b.strip()]
                changes.append(f"replace_bullets {n}: {len(model[n-1]['bullets'])} -> {len(new)} bullets")
                model[n - 1]["bullets"] = new
        elif kind == "set_caption" and len(op) >= 3:
            n = int(op[1])
            if 1 <= n <= len(model):
                changes.append(f"set_caption {n}: '{model[n-1]['caption']}' -> '{op[2]}'")
                model[n - 1]["caption"] = op[2]
        elif kind == "add_slide" and len(op) >= 8:
            after = int(op[1])
            bullets = [b.strip() for b in op[4].split(";;") if b.strip()]
            new = {"title": op[3], "bullets": bullets, "caption": op[5],
                   "notes": op[7] if len(op) > 7 else "",
                   "role": op[2] or "content", "evidence": op[6] if len(op) > 6 else "",
                   "source": "edit-op", "minutes": 1.0, "verdict": "keep", "n": "new"}
            pos = min(max(after, 0), len(model))
            model.insert(pos, new)
            changes.append(f"add_slide after {after}: inserted '{op[3]}' at position {pos + 1}")
        else:
            changes.append(f"OP ignored (unrecognized or malformed): {'|'.join(op)}")
    return model, changes


def diff_models(before, after):
    lines = []
    lines.append(f"slides: {len(before)} -> {len(after)}")
    bt = [s["title"] for s in before]
    at = [s["title"] for s in after]
    for t in bt:
        if t not in at:
            lines.append(f"removed title: {t}")
    for t in at:
        if t not in bt:
            lines.append(f"added title: {t}")
    for i, (b, a) in enumerate(zip(before, after), 1):
        if b["title"] == a["title"] and b["bullets"] != a["bullets"]:
            lines.append(f"slide {i} '{a['title']}': bullets changed")
        if b["title"] == a["title"] and b.get("caption", "") != a.get("caption", ""):
            lines.append(f"slide {i} '{a['title']}': caption changed")
    return lines


# ---------------------------------------------------------------- commands

def cmd_auto(args):
    case_id, _contract = read_case(args.case)
    corpus, files = scan_materials(args.input_dir)
    os.makedirs(args.work, exist_ok=True)
    if guard_mispointed(args.input_dir, args.out, files):
        return 0
    task_text = ""
    if args.task and os.path.isfile(args.task):
        with open(args.task, encoding="utf-8", errors="replace") as fh:
            task_text = fh.read()
    ledger_path = os.path.join(args.work, "ledger.txt")
    if not os.path.isfile(ledger_path):
        with open(ledger_path, "w", encoding="utf-8") as fh:
            fh.write(mine_ledger(corpus, task_text))
        print(f"ledger mined -> {ledger_path}")
    template, slides, _ops = parse_ledger(ledger_path)
    for m in ledger_missing(slides):
        print(m)
    uncertainties = []
    if not files:
        uncertainties.append("no readable materials found under --input-dir; deck is a skeleton only")
    if not corpus:
        uncertainties.append("source corpus empty; number-drift gate has nothing to trace against")
    pptx, ok, report, _r = assemble(
        args.out, args.work, case_id, template, slides, corpus, files,
        ["- v1 (auto): provisional contract-complete deck built from mined ledger",
         f"- materials scanned: {len(files)} file(s)"],
        status="completed" if files else "partial", uncertainties=uncertainties)
    print(f"deck -> {pptx} ({report['slides']} slides), verify={report['verdict']}")
    print("result.json written; edit work/ledger.txt then run build to refine.")
    return 0


def cmd_build(args):
    case_id, _c = read_case(args.case)
    corpus, files = scan_materials(args.input_dir)
    if guard_mispointed(args.input_dir, args.out, files):
        return 0
    ledger_path = args.ledger or os.path.join(args.work, "ledger.txt")
    template, slides, _ops = parse_ledger(ledger_path)
    if not slides:
        print(f"MISSING ledger rows: {ledger_path} has no SLIDE rows — run auto first")
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "result.json"), "w", encoding="utf-8") as fh:
            json.dump({"case_id": case_id, "status": "partial",
                       "可编辑演示文件": {}, "页级证据映射": {}, "渲染与版本记录": {},
                       "sources": files,
                       "uncertainties": ["ledger empty; no deck built"]},
                      fh, ensure_ascii=False, indent=1)
        return 0
    missing = ledger_missing(slides)
    for m in missing:
        print(m)
    pptx, ok, report, _r = assemble(
        args.out, args.work, case_id, template, slides, corpus, files,
        ["- build: deck compiled from ledger.txt",
         f"- ledger MISSING items: {len(missing)}"],
        uncertainties=(["ledger has MISSING items; see stdout"] if missing else []))
    print(f"deck -> {pptx} ({report['slides']} slides), verify={report['verdict']}")
    return 0  # result.json written => exit 0; only verify FAIL is non-zero


def cmd_edit(args):
    case_id, _c = read_case(args.case)
    corpus, files = scan_materials(args.input_dir)
    src = args.pptx or os.path.join(args.out, "deck.pptx")
    if not os.path.isfile(src):
        print(f"MISSING source pptx: {src} — run auto/build first")
        return 0
    ledger_path = args.ledger or os.path.join(args.work, "ledger.txt")
    template, _slides, ops = parse_ledger(ledger_path)
    before, problems = read_pptx(src)
    if problems:
        print("source pptx problems: " + "; ".join(problems))
    model = []
    for i, m in enumerate(before, 1):
        model.append({"n": str(i), "role": "content", "title": m["title"],
                      "bullets": m["bullets"], "caption": m["caption"],
                      "evidence": "carried from source deck (see evidence_map)",
                      "notes": m["notes"], "source": os.path.basename(src),
                      "minutes": 1.0, "verdict": "keep"})
    # preserve ledger evidence anchors by title when available
    _t, ledger_slides, _o = parse_ledger(ledger_path)
    ev_by_title = {s["title"]: s for s in ledger_slides}
    for m in model:
        if m["title"] in ev_by_title:
            m["evidence"] = ev_by_title[m["title"]]["evidence"]
            m["role"] = ev_by_title[m["title"]]["role"]
            m["minutes"] = ev_by_title[m["title"]]["minutes"]
    after, changes = apply_ops(model, ops)
    rollback_dir = os.path.join(args.work, "rollback")
    os.makedirs(rollback_dir, exist_ok=True)
    rollback = os.path.join(rollback_dir, "deck-before-edit.pptx")
    shutil.copyfile(src, rollback)
    diff = diff_models(before, after)
    change_lines = ["- edit: OP rows applied to existing deck",
                    f"- rollback point: work/rollback/deck-before-edit.pptx",
                    "- note: edit rewrites OOXML parts from the slide model; "
                    "text/notes/captions preserved, masters regenerated by slideforge"]
    change_lines += [f"  - {c}" for c in changes]
    change_lines += ["- diff:"] + [f"  - {d}" for d in diff]
    pptx, ok, report, _r = assemble(args.out, args.work, case_id, template,
                                    after, corpus, files, change_lines)
    with open(os.path.join(args.out, "edit_diff.json"), "w", encoding="utf-8") as fh:
        json.dump({"changes": changes, "diff": diff,
                   "before_slides": len(before), "after_slides": len(after)},
                  fh, ensure_ascii=False, indent=1)
    print("\n".join(changes) if changes else "no OP rows found in ledger")
    print("\n".join(diff))
    print(f"edited deck -> {pptx}, verify={report['verdict']}")
    return 0


def cmd_verify(args):
    corpus, _files = scan_materials(args.input_dir)
    ledger_path = args.ledger or os.path.join(args.work, "ledger.txt")
    template, slides, _ops = parse_ledger(ledger_path)
    pptx = args.pptx or os.path.join(args.out, "deck.pptx")
    ok, report = verify_deck(pptx, slides, corpus, template)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print("VERIFY " + report["verdict"])
    return 0 if ok else 1


def cmd_diff(args):
    a, pa = read_pptx(args.before)
    b, pb = read_pptx(args.after)
    print(json.dumps({"before_problems": pa, "after_problems": pb,
                      "diff": diff_models(a, b)}, ensure_ascii=False, indent=1))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="slideforge")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--ledger", default="")
    ap.add_argument("--pptx", default="")
    ap.add_argument("--auto", action="store_true", help="mine ledger + provisional full build")
    ap.add_argument("command", nargs="?", default="",
                    choices=["", "build", "edit", "verify", "diff"])
    ap.add_argument("--before", default="")
    ap.add_argument("--after", default="")
    args = ap.parse_args(argv)
    if args.auto:
        return cmd_auto(args)
    if args.command == "build":
        return cmd_build(args)
    if args.command == "edit":
        return cmd_edit(args)
    if args.command == "verify":
        return cmd_verify(args)
    if args.command == "diff":
        return cmd_diff(args)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
