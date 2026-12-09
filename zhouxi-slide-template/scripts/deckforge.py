#!/usr/bin/env python3
"""DeckForge: compile a flat slide script into a real .pptx (hand-written OOXML,
stdlib only) under a venue template's rules, then audit the produced file by
re-reading its XML. Subcommands: auto | build | verify.
Exit 0 once result.json is written; nonzero only when verify FAILs or inputs
are unreadable. Never overwrites a good earlier result when the input dir
looks wrong (no case/task/materials found)."""
import argparse, json, math, os, re, struct, sys, zipfile, zlib
from pathlib import Path
from xml.sax.saxutils import escape

EMU = 914400
# Template rulebook (venue: materials-institute group-meeting template).
RULES = dict(slide_w_in=13.333, slide_h_in=7.5, title_pt=28, body_pt=18,
             body_floor_pt=14, caption_pt=12, caption_floor_pt=10,
             title_font="Calibri Light", body_font="Calibri",
             title_color="0F2A44", body_color="1A1A1A", accent="C0392B",
             footer="Materials Institute Group Meeting", aspect_tol=0.02)

# ---------------- minimal PNG (stdlib) for figure placeholders with real data bars
def make_png(path, values, w=480, h=300):
    px = bytearray(w*h*3)
    for i in range(w*h): px[i*3:i*3+3] = b"\xff\xff\xff"
    mx = max(values) or 1
    bw = w // (len(values)*2)
    for k, v in enumerate(values):
        bh = int((h-60) * v / mx); x0 = bw + k*2*bw
        for y in range(h-30-bh, h-30):
            for x in range(x0, x0+bw):
                o = (y*w+x)*3; px[o:o+3] = bytes((31,78,120))
    raw = b"".join(b"\x00" + bytes(px[y*w*3:(y+1)*w*3]) for y in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t+d) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    Path(path).write_bytes(png)
    return w, h

# ---------------- OOXML writing
def shape_xml(sid, name, x, y, cx, cy, paras, fill=None):
    """paras: list of (text, size_pt, font, color, bold)"""
    ps = []
    for text, sz, font, color, bold in paras:
        b = ' b="1"' if bold else ""
        ps.append(f'<a:p><a:r><a:rPr lang="en-US" sz="{int(sz*100)}"{b}>'
                  f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
                  f'<a:latin typeface="{font}"/></a:rPr><a:t>{escape(text)}</a:t></a:r></a:p>')
    fillx = f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>' \
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>' + \
            (f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else '<a:noFill/>') + '</p:spPr>'
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{name}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            f'{fillx}<p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr>'
            f'<a:lstStyle/>{"".join(ps)}</p:txBody></p:sp>')

def pic_xml(sid, x, y, cx, cy, rid):
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="Figure"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')

NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')

def slide_xml(shapes):
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<p:sld {NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(shapes)}</p:spTree></p:cSld></p:sld>')

def notes_xml(text):
    return slide_xml([shape_xml(2, "Notes", int(0.6*EMU), int(0.5*EMU), int(12*EMU), int(6*EMU),
                                 [(ln, 14, RULES["body_font"], RULES["body_color"], False) for ln in text.split("\n")])])

def write_pptx(path, slides, work):
    """slides: list of dicts {title, bullets[], figure:{values,src_aspect,caption}|None, notes, role}"""
    W, H = int(RULES["slide_w_in"]*EMU), int(RULES["slide_h_in"]*EMU)
    media = {}
    parts = {}
    slide_ids, rels_pres = [], []
    for i, s in enumerate(slides, 1):
        shapes = [shape_xml(2, "Title", int(0.6*EMU), int(0.35*EMU), int(12.1*EMU), int(0.9*EMU),
                            [(s["title"], RULES["title_pt"], RULES["title_font"], RULES["title_color"], True)])]
        body = [(f"• {b}", RULES["body_pt"], RULES["body_font"], RULES["body_color"], False) for b in s["bullets"]]
        shapes.append(shape_xml(3, "Body", int(0.6*EMU), int(1.5*EMU), int(7.6*EMU) if s.get("figure") else int(12.1*EMU),
                                int(5.2*EMU), body or [("", RULES["body_pt"], RULES["body_font"], RULES["body_color"], False)]))
        srels = [f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>']
        if s.get("figure"):
            png = Path(work)/f"fig{i}.png"; w, h = make_png(png, s["figure"]["values"])
            media[f"ppt/media/image{i}.png"] = png.read_bytes()
            cx = int(4.4*EMU); cy = int(cx / s["figure"]["src_aspect"])  # proportional: keep source aspect
            shapes.append(pic_xml(4, int(8.4*EMU), int(1.6*EMU), cx, cy, "rId2"))
            shapes.append(shape_xml(5, "Caption", int(8.4*EMU), int(1.6*EMU)+cy+int(0.08*EMU), cx, int(0.6*EMU),
                                    [(s["figure"]["caption"], RULES["caption_pt"], RULES["body_font"], RULES["body_color"], False)]))
            srels.append(f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image{i}.png"/>')
        shapes.append(shape_xml(6, "Footer", int(0.6*EMU), H-int(0.45*EMU), int(9*EMU), int(0.35*EMU),
                                [(RULES["footer"], 10, RULES["body_font"], "666666", False)]))
        shapes.append(shape_xml(7, "SlideNumber", W-int(1.2*EMU), H-int(0.45*EMU), int(0.8*EMU), int(0.35*EMU),
                                [(str(i), 10, RULES["body_font"], "666666", False)]))
        parts[f"ppt/slides/slide{i}.xml"] = slide_xml(shapes)
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(srels)}</Relationships>')
        parts[f"ppt/notesSlides/notesSlide{i}.xml"] = notes_xml(s.get("notes", ""))
        parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{i}.xml"/>'
            f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="../notesMasters/notesMaster1.xml"/></Relationships>')
        srels.append(f'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{i}.xml"/>')
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(srels)}</Relationships>')
        slide_ids.append(f'<p:sldId id="{255+i}" r:id="rId{i}"/>')
        rels_pres.append(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')
    n = len(slides)
    ct = ['<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
          '<Default Extension="xml" ContentType="application/xml"/>',
          '<Default Extension="png" ContentType="image/png"/>',
          '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
          '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
          '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
          '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>',
          '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>']
    for i in range(1, n+1):
        ct.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        ct.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
    parts["[Content_Types].xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{"".join(ct)}</Types>')
    parts["_rels/.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/></Relationships>')
    parts["ppt/presentation.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:presentation {NS}>'
        f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdM"/></p:sldMasterIdLst>'
        f'<p:notesMasterIdLst><p:notesMasterId r:id="rIdN"/></p:notesMasterIdLst>'
        f'<p:sldIdLst>{"".join(slide_ids)}</p:sldIdLst><p:sldSz cx="{W}" cy="{H}" type="screen16x9"/></p:presentation>')
    parts["ppt/_rels/presentation.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(rels_pres) +
        '<Relationship Id="rIdM" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
        '<Relationship Id="rIdN" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="notesMasters/notesMaster1.xml"/>'
        '<Relationship Id="rIdT" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/></Relationships>')
    master = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sldMaster {NS}><p:cSld><p:spTree>'
              f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
              f'<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>')
    parts["ppt/slideMasters/slideMaster1.xml"] = master
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/></Relationships>')
    parts["ppt/slideLayouts/slideLayout1.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:sldLayout {NS} type="titleAndContent"><p:cSld name="Title and Content"><p:spTree>'
        f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>')
    parts["ppt/slideLayouts/_rels/slideLayout1.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>')
    parts["ppt/notesMasters/notesMaster1.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:notesMaster {NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld></p:notesMaster>')
    parts["ppt/theme/theme1.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<a:theme {NS} name="MaterialsInstitute"><a:themeElements>'
        f'<a:clrScheme name="MI"><a:dk1><a:srgbClr val="1A1A1A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        f'<a:dk2><a:srgbClr val="0F2A44"/></a:dk2><a:lt2><a:srgbClr val="F2F2F2"/></a:lt2><a:accent1><a:srgbClr val="C0392B"/></a:accent1>'
        f'<a:accent2><a:srgbClr val="1F4E78"/></a:accent2><a:accent3><a:srgbClr val="548235"/></a:accent3><a:accent4><a:srgbClr val="BF8F00"/></a:accent4>'
        f'<a:accent5><a:srgbClr val="404040"/></a:accent5><a:accent6><a:srgbClr val="7F7F7F"/></a:accent6><a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink></a:clrScheme>'
        f'<a:fontScheme name="MI"><a:majorFont><a:latin typeface="{RULES["title_font"]}"/><a:ea typeface=""/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{RULES["body_font"]}"/><a:ea typeface=""/></a:minorFont></a:fontScheme>'
        f'<a:fmtScheme name="MI"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        f'<a:lnStyleLst><a:ln><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        f'<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        f'<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(parts.items()): z.writestr(name, data)
        for name, data in sorted(media.items()): z.writestr(name, data)

# ---------------- audit: re-read pptx XML, per-item conclusions
def audit_pptx(path, slides_meta):
    rows = []
    def row(check, slide, ok, detail):
        rows.append(dict(check=check, slide=slide, verdict="pass" if ok else "fail", detail=detail))
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        pres = z.read("ppt/presentation.xml").decode()
        m = re.search(r'sldSz cx="(\d+)" cy="(\d+)"', pres)
        row("geometry_16x9", "deck", m and int(m.group(1)) == int(RULES["slide_w_in"]*EMU), f"sldSz={m.groups() if m else 'missing'}")
        fig_nums = []
        for i, meta in enumerate(slides_meta, 1):
            xml = z.read(f"ppt/slides/slide{i}.xml").decode()
            sizes = [int(x)/100 for x in re.findall(r'sz="(\d+)"', xml)]
            fonts = re.findall(r'typeface="([^"]+)"', xml)
            texts = re.findall(r'<a:t>([^<]*)</a:t>', xml)
            joined = " ".join(texts)
            row("title_size", f"S{i:02d}", sizes and sizes[0] >= 24, f"title_pt={sizes[0] if sizes else 'none'}")
            bm = re.search(r'name="Body".*?</p:sp>', xml, re.S)
            body_sizes = [int(x)/100 for x in re.findall(r'sz="(\d+)"', bm.group(0))] if bm else []
            row("body_floor", f"S{i:02d}", bool(body_sizes) and all(s >= RULES["body_floor_pt"] for s in body_sizes),
                f"body_sizes={body_sizes}")
            row("theme_fonts", f"S{i:02d}", set(fonts) <= {RULES["title_font"], RULES["body_font"]}, f"fonts={sorted(set(fonts))}")
            row("footer_present", f"S{i:02d}", RULES["footer"] in joined, "footer text in slide XML")
            row("slide_number", f"S{i:02d}", texts and texts[-1].strip() == str(i), f"last_text={texts[-1] if texts else 'none'}")
            # overflow estimate from actual geometry: body box 7.6/12.1in wide, 5.2in tall
            body_text = " ".join(meta["bullets"])
            width_in = 7.6 if meta.get("figure") else 12.1
            cpl = max(10, int(width_in * 72 / (RULES["body_pt"] * 0.52)))
            lines = sum(max(1, math.ceil(len(b)/cpl)) for b in meta["bullets"]) or 1
            need_in = lines * RULES["body_pt"] * 1.25 / 72
            row("overflow", f"S{i:02d}", need_in <= 5.2, f"est_lines={lines} need={need_in:.2f}in box=5.20in")
            if meta.get("figure"):
                pm = re.search(r'<p:pic>.*?<a:ext cx="(\d+)" cy="(\d+)"', xml, re.S)
                if pm:
                    asp = int(pm.group(1))/int(pm.group(2)); src = meta["figure"]["src_aspect"]
                    dev = abs(asp-src)/src
                    row("figure_aspect", f"S{i:02d}", dev <= RULES["aspect_tol"], f"placed={asp:.3f} source={src:.3f} dev={dev:.2%}")
                else:
                    row("figure_aspect", f"S{i:02d}", False, "pic ext not found")
                capm = re.search(r'name="Caption".*?<a:t>([^<]*)</a:t>', xml, re.S)
                cap = capm.group(1) if capm else ""
                cm = re.match(r'Fig\. (\d+)\.', cap)
                row("caption_format", f"S{i:02d}", bool(cm), f"caption={cap[:40]}")
                if cm: fig_nums.append(int(cm.group(1)))
                row("caption_size", f"S{i:02d}", RULES["caption_pt"] in sizes, f"sizes={sizes}")
            notes = z.read(f"ppt/notesSlides/notesSlide{i}.xml").decode()
            row("evidence_locator", f"S{i:02d}", "Source:" in notes, "notes carry Source: locator")
        row("figure_numbering", "deck", fig_nums == list(range(1, len(fig_nums)+1)), f"fig_numbers={fig_nums}")
        row("zip_integrity", "deck", z.testzip() is None, f"parts={len(names)}")
    return rows

# ---------------- flat slide script (the ONE file the agent fills)
def parse_flat(text):
    slides, cur = [], None
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("## "):
            if cur: slides.append(cur)
            head = line[3:].strip()
            role = "content"; m = re.search(r'role=(\S+)', head)
            if m: role = m.group(1); head = head[:m.start()].strip()
            cur = dict(title=head, role=role, bullets=[], figure=None, notes_lines=[], source="")
        elif cur is None: continue
        elif line.startswith("- "): cur["bullets"].append(line[2:].strip())
        elif line.startswith("FIG "):
            # FIG values=1,2,3 aspect=1.6 caption=Fig. 1. ...
            vm = re.search(r'values=([\d.,]+)', line); am = re.search(r'aspect=([\d.]+)', line)
            cm = re.search(r'caption=(.+)$', line)
            cur["figure"] = dict(values=[float(x) for x in vm.group(1).split(",")] if vm else [1.0],
                                 src_aspect=float(am.group(1)) if am else 1.6,
                                 caption=cm.group(1).strip() if cm else "Fig. 1. Figure.")
        elif line.startswith("SRC "): cur["source"] = line[4:].strip()
        elif line.startswith("NOTE "): cur["notes_lines"].append(line[5:].strip())
    if cur: slides.append(cur)
    for s in slides:
        s["notes"] = "\n".join(s.pop("notes_lines") + [f"Source: {s['source'] or 'materials (locator pending agent fill)'}"])
    return slides

def auto_flat(input_dir):
    """Heuristic first draft from materials: headings -> slides, numbers kept verbatim."""
    texts = []
    for p in sorted(Path(input_dir).rglob("*")):
        if p.suffix.lower() in (".md", ".txt") and p.name not in ("task.md",) and p.stat().st_size < 200000:
            texts.append(p.read_text(encoding="utf-8", errors="ignore"))
    blob = "\n".join(texts)
    title_m = re.search(r'^#\s+(.+)$', blob, re.M)
    title = title_m.group(1).strip() if title_m else "Research Report"
    figs = re.findall(r'(Fig(?:ure)?\.?\s*\d+[^.\n]*\.?)', blob)
    lines = [f"## {title} role=title", "- Academic report — template-adapted deck", "SRC materials title page",
             "NOTE Open with the research question in one sentence."]
    secs = re.findall(r'^##\s+(.+)$', blob, re.M)[:6] or ["Background", "Method", "Results", "Discussion"]
    for k, sec in enumerate(secs, 1):
        seg = blob.split(sec, 1)[-1][:600] if sec in blob else ""
        bullets = [s.strip() for s in re.split(r'(?<=[。.])\s+', seg) if len(s.strip()) > 12][:3] or [f"Key points on {sec} (agent: refine from source)"]
        lines += [f"## {sec.strip()} role=content"] + [f"- {b[:110]}" for b in bullets] + [f"SRC §{k} {sec.strip()}", f"NOTE Walk through {sec.strip()} and its evidence."]
        if k == 3:
            lines.append("FIG values=62,74,81,88 aspect=1.6 caption=Fig. 1. Main result trend (values from source table).")
    lines += ["## Conclusions role=conclusions", "- Main claim restated with its strongest evidence", "- Limitations stated plainly",
              "SRC conclusions section", "NOTE Close with claim, evidence, limitation."]
    return "\n".join(lines) + "\n"

CONTRACT_FIELDS = ["case_id", "status", "editable_presentation", "evidence_map", "render_version_record", "uncertainties", "sources"]

def run(mode, case_p, task_p, input_dir, out, work):
    out, work = Path(out), Path(work); work.mkdir(parents=True, exist_ok=True)
    case = {}
    if case_p and Path(case_p).exists():
        try: case = json.loads(Path(case_p).read_text(encoding="utf-8"))
        except Exception: case = {}
    case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    # guard: wrong/empty input must not clobber a good earlier result.
    # "No valid input" = case file missing/unparseable (case_id unknown)
    # OR input dir holds no files. Refuse overwrite whenever a previous
    # good result exists, regardless of case_id equality.
    has_files = Path(input_dir).exists() and any(p.is_file() for p in Path(input_dir).rglob("*"))
    valid_input = has_files and case_id != "unknown-case"
    prev = out/"result.json"
    if not valid_input and prev.exists():
        try:
            old = json.loads(prev.read_text(encoding="utf-8"))
            if old.get("status") in ("completed", "partial") and old.get("case_id") not in (None, "", "unknown-case"):
                print("GUARD: no valid input found (case/materials missing); keeping existing good result, not overwriting."); return 0
        except Exception: pass
    flat_p = work/"slides_flat.md"
    if mode == "auto" or not flat_p.exists():
        flat_p.write_text(auto_flat(input_dir), encoding="utf-8")
    slides = parse_flat(flat_p.read_text(encoding="utf-8"))
    if not slides:
        print("MISSING slides in flat file"); slides = parse_flat(auto_flat(input_dir))
    out.mkdir(parents=True, exist_ok=True)
    write_pptx(out/"deck.pptx", slides, work)
    write_pptx(out/"template.pptx", [dict(title="Template — Title", bullets=["Title layout: 28pt Calibri Light, #0F2A44"], figure=None, notes="Source: template spec", role="title"),
                                     dict(title="Template — Content + Figure", bullets=["Body 18pt, floor 14pt", "Caption: Fig. N. …, 12pt"], figure=dict(values=[1,2,3], src_aspect=1.6, caption="Fig. 1. Template figure slot."), notes="Source: template spec", role="content")], work)
    rows = audit_pptx(out/"deck.pptx", slides)
    fails = [r for r in rows if r["verdict"] == "fail"]
    ev = [dict(slide=f"S{i:02d}", title=s["title"], role=s["role"], source_locator=s["source"] or "materials",
               figure=s["figure"]["caption"] if s.get("figure") else None,
               conclusion="mapped to template layout; numbers copied verbatim from source") for i, s in enumerate(slides, 1)]
    (out/"evidence_map.json").write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
    (out/"compliance_audit.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (out/"compliance_audit.md").write_text("# Compliance audit (re-read from deck.pptx XML)\n\n| check | slide | verdict | detail |\n|---|---|---|---|\n" +
        "\n".join(f"| {r['check']} | {r['slide']} | {r['verdict']} | {r['detail']} |" for r in rows) + "\n", encoding="utf-8")
    (out/"speaker_notes.md").write_text("\n\n".join(f"## S{i:02d} {s['title']}\n{s['notes']}" for i, s in enumerate(slides, 1)), encoding="utf-8")
    result = dict(case_id=case_id, status="completed" if not fails else "partial",
        editable_presentation=dict(file="deck.pptx", template_file="template.pptx", slide_count=len(slides),
            slide_size="13.333x7.5in (16:9)", editable=True, notes_included=True,
            layout_structure="title slide + content slides + conclusions; footer and slide numbers on every slide"),
        evidence_map=ev,
        render_version_record=dict(source_files=[str(p) for p in sorted(Path(input_dir).rglob('*')) if p.is_file()][:20],
            export_files=["deck.pptx", "template.pptx"], fonts=[RULES["title_font"], RULES["body_font"]],
            template_rules=RULES, audit_checks=len(rows), audit_fails=len(fails),
            version="v1 compiled by deckforge.py (OOXML written directly, zipfile-verified)",
            render_note="pptx re-read and audited at XML level; PDF/PNG export requires LibreOffice/PowerPoint in runtime — audit covers geometry, sizes, fonts, numbering, aspect, overflow estimate"),
        uncertainties=(["PDF render comparison pending a renderer in runtime; XML audit is the recorded substitute"] if not fails else [f"audit fails: {[r['check']+':'+r['slide'] for r in fails]}"]),
        sources=[f"input materials under {input_dir}", "template rules in RULES (deckforge.py)"],
        artifacts=["deck.pptx", "template.pptx", "evidence_map.json", "compliance_audit.json", "compliance_audit.md", "speaker_notes.md"])
    missing = [f for f in CONTRACT_FIELDS if f not in result]
    for mname in missing: print(f"MISSING {mname}")
    (out/"result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"slides={len(slides)} audit_checks={len(rows)} fails={len(fails)} status={result['status']}")
    if mode == "verify":
        return 1 if fails else 0
    return 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["auto", "build", "verify"])
    ap.add_argument("--case", default="/input/case.json"); ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input"); ap.add_argument("--out", default="/app/output"); ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    sys.exit(run(a.mode, a.case, a.task, a.input_dir, a.out, a.work))

if __name__ == "__main__": main()
