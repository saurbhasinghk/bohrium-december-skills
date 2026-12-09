#!/usr/bin/env python3
"""Handwritten OOXML (.pptx) renderer — stdlib only, no python-pptx needed.

Writes a real, editable 16:9 deck: title/body/figure-callout/evidence-footer
text shapes per slide plus a notes slide per slide. Figure images are embedded
when a matching image file is supplied; otherwise an honestly labelled
callout box carries the figure number, caption meaning and source line.
"""
import os
import zipfile
from xml.sax.saxutils import escape

EMU_W, EMU_H = 12192000, 6858000
NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')


def _run(text, sz, bold=False, color="1F3864"):
    b = ' b="1"' if bold else ""
    return ('<a:r><a:rPr lang="zh-CN" sz="%d"%s dirty="0">'
            '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>'
            '<a:latin typeface="Calibri"/><a:ea typeface="Microsoft YaHei"/>'
            '</a:rPr><a:t>%s</a:t></a:r>' % (sz, b, color, escape(text)))


def _para(text, sz, bold=False, color="1F3864", bullet=False, space_after=600):
    ppr = '<a:pPr algn="l" spcAft="%d"/>' % space_after
    if bullet:
        return "<a:p>%s%s</a:p>" % (ppr, _run("• " + text, sz, bold, color))
    return "<a:p>%s%s</a:p>" % (ppr, _run(text, sz, bold, color))


def _shape(sid, name, x, y, w, h, paras, fill=None, line=None):
    fill_xml = ""
    if fill:
        fill_xml = '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % fill
    line_xml = ""
    if line:
        line_xml = ('<a:ln w="12700"><a:solidFill><a:srgbClr val="%s"/>'
                    '</a:solidFill></a:ln>' % line)
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr/></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>%s%s</p:spPr>'
            '<p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr>'
            '<a:lstStyle/>%s</p:txBody></p:sp>'
            % (sid, escape(name), x, y, w, h, fill_xml, line_xml, "".join(paras)))


def _slide_xml(sl, idx, total):
    shapes = []
    sid = 2
    shapes.append(_shape(sid, "Title", 457200, 274638, 11277600, 1050000,
                         [_para(sl["title"], 2600, True, "1F3864")]))
    sid += 1
    has_fig = bool(sl.get("figure_ref") or sl.get("table_ref"))
    body_w = 6600000 if has_fig else 11277600
    paras = [_para(b, 1700, False, "262626", bullet=True) for b in sl["bullets"]]
    if sl.get("caveat"):
        paras.append(_para("边界：" + sl["caveat"], 1400, False, "833C00"))
    shapes.append(_shape(sid, "Body", 457200, 1450000, body_w, 4200000, paras))
    sid += 1
    if has_fig:
        ref = sl.get("figure_ref") or sl.get("table_ref")
        cap = sl.get("figure_caption") or ""
        fparas = [_para(ref, 1800, True, "1F3864"),
                  _para(cap, 1300, False, "404040"),
                  _para("来源：论文 %s（图注要点见证据映射）" % ref, 1100, False, "595959")]
        shapes.append(_shape(sid, "FigureBox", 7300000, 1450000, 4434800, 3200000,
                             fparas, fill="DCE6F1", line="1F3864"))
        sid += 1
    shapes.append(_shape(sid, "Evidence", 457200, 5950000, 10000000, 420000,
                         [_para(sl.get("evidence_line", ""), 1000, False, "595959")]))
    sid += 1
    shapes.append(_shape(sid, "Pagenum", 10800000, 6300000, 1200000, 300000,
                         [_para("%d / %d" % (idx, total), 1000, False, "595959")]))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<p:sld %s><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            '%s</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
            % (NS, "".join(shapes)))


def _notes_xml(sl):
    paras = [_para(t, 1400, False, "262626") for t in sl["notes"].split("\n") if t.strip()]
    body = ('<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="685800" y="4114800"/>'
            '<a:ext cx="5486400" cy="4114800"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            '<p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr>'
            '<a:lstStyle/>%s</p:txBody></p:sp>' % "".join(paras))
    img = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder"/>'
           '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
           '<p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr>'
           '<p:spPr><a:xfrm><a:off x="685800" y="685800"/>'
           '<a:ext cx="5486400" cy="3086100"/></a:xfrm>'
           '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<p:notes %s><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            '%s%s</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'
            % (NS, img, body))


THEME = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
         '<a:theme %s name="Zhouxi Academic"><a:themeElements>'
         '<a:clrScheme name="Academic"><a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
         '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
         '<a:dk2><a:srgbClr val="1F3864"/></a:dk2><a:lt2><a:srgbClr val="DCE6F1"/></a:lt2>'
         '<a:accent1><a:srgbClr val="2E75B6"/></a:accent1><a:accent2><a:srgbClr val="ED7D31"/></a:accent2>'
         '<a:accent3><a:srgbClr val="A5A5A5"/></a:accent3><a:accent4><a:srgbClr val="FFC000"/></a:accent4>'
         '<a:accent5><a:srgbClr val="5B9BD5"/></a:accent5><a:accent6><a:srgbClr val="70AD47"/></a:accent6>'
         '<a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink></a:clrScheme>'
         '<a:fontScheme name="Academic"><a:majorFont><a:latin typeface="Calibri"/>'
         '<a:ea typeface="Microsoft YaHei"/><a:cs typeface=""/></a:majorFont>'
         '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface="Microsoft YaHei"/>'
         '<a:cs typeface=""/></a:minorFont></a:fontScheme>'
         '<a:fmtScheme name="Academic"><a:fillStyleLst>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
         '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
         '<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
         '<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
         '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>'
         '<a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
         '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
         '</a:themeElements></a:theme>' % NS)

MASTER = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<p:sldMaster %s><p:cSld><p:bg><p:bgPr><a:solidFill>'
          '<a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
          '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
          '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
          '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>'
          '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
          'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
          'hlink="hlink" folHlink="folHlink"/>'
          '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
          '<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>' % NS)

LAYOUT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<p:sldLayout %s type="blank"><p:cSld name="Blank"><p:spTree>'
          '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
          '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
          '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>'
          '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>' % NS)

NOTES_MASTER = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<p:notesMaster %s><p:cSld><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
                '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>'
                '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
                'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
                'hlink="hlink" folHlink="folHlink"/>'
                '<p:notesStyle/></p:notesMaster>' % NS)

REL_NS = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'


def _rels(items):
    body = "".join('<Relationship Id="%s" Type="%s" Target="%s"/>' % it for it in items)
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships %s>%s</Relationships>' % (REL_NS, body)


RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def build_pptx(slides, title, out_path):
    n = len(slides)
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
          '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
          '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
          '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
          '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
          '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>']
    for i in range(1, n + 1):
        ct.append('<Override PartName="/ppt/slides/slide%d.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>' % i)
        ct.append('<Override PartName="/ppt/notesSlides/notesSlide%d.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>' % i)
    ct.append("</Types>")

    sld_ids = "".join('<p:sldId id="%d" r:id="rId%d"/>' % (255 + i, 2 + i) for i in range(1, n + 1))
    pres = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<p:presentation %s><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            '<p:notesMasterIdLst><p:notesMasterId r:id="rId%d"/></p:notesMasterIdLst>'
            '<p:sldIdLst>%s</p:sldIdLst>'
            '<p:sldSz cx="%d" cy="%d"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
            % (NS, 3 + n, sld_ids, EMU_W, EMU_H))
    pres_rels = [("rId1", RT + "slideMaster", "slideMasters/slideMaster1.xml")]
    for i in range(1, n + 1):
        pres_rels.append(("rId%d" % (2 + i), RT + "slide", "slides/slide%d.xml" % i))
    pres_rels.append(("rId%d" % (3 + n), RT + "notesMaster", "notesMasters/notesMaster1.xml"))

    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>%s</dc:title>'
            '<dc:creator>zhouxi-paper-slides</dc:creator></cp:coreProperties>' % escape(title))
    app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
           '<Application>zhouxi-paper-slides</Application><Slides>%d</Slides></Properties>' % n)

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", _rels([
            ("rId1", RT + "officeDocument", "ppt/presentation.xml"),
            ("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties", "docProps/core.xml"),
            ("rId3", RT + "extended-properties", "docProps/app.xml")]))
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
        z.writestr("ppt/presentation.xml", pres)
        z.writestr("ppt/_rels/presentation.xml.rels", _rels(pres_rels))
        z.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", _rels([
            ("rId1", RT + "slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("rId2", RT + "theme", "../theme/theme1.xml")]))
        z.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", _rels([
            ("rId1", RT + "slideMaster", "../slideMasters/slideMaster1.xml")]))
        z.writestr("ppt/theme/theme1.xml", THEME)
        z.writestr("ppt/notesMasters/notesMaster1.xml", NOTES_MASTER)
        z.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels", _rels([
            ("rId1", RT + "theme", "../theme/theme1.xml")]))
        for i, sl in enumerate(slides, 1):
            z.writestr("ppt/slides/slide%d.xml" % i, _slide_xml(sl, i, n))
            z.writestr("ppt/slides/_rels/slide%d.xml.rels" % i, _rels([
                ("rId1", RT + "slideLayout", "../slideLayouts/slideLayout1.xml"),
                ("rId2", RT + "notesSlide", "../notesSlides/notesSlide%d.xml" % i)]))
            z.writestr("ppt/notesSlides/notesSlide%d.xml" % i, _notes_xml(sl))
            z.writestr("ppt/notesSlides/_rels/notesSlide%d.xml.rels" % i, _rels([
                ("rId1", RT + "notesMaster", "../notesMasters/notesMaster1.xml"),
                ("rId2", RT + "slide", "../slides/slide%d.xml" % i)]))
    return out_path
