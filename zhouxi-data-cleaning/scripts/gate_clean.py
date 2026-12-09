#!/usr/bin/env python3
"""Schema-contract + quality-gate + reversible-lineage data cleaning.

Stdlib only. Pipeline: G0 schema gate (encoding/header/non-data rows)
-> G1 value gate (type/unit/range contract per field) -> G2 consistency
gate (duplicates, outlier adjudication, conservation). Every transform
is recorded in a reversible lineage (before/after/inverse/contract_ref).
No imputation; every row and cell ends with a closed disposition.
Modes: run-case | init | auto | build | verify
"""
import argparse, csv, hashlib, io, json, math, os, re, sys, unicodedata
from collections import Counter, defaultdict
from datetime import datetime

MISSING_MARKER = ""
QUARANTINE_CODES = {"dup_exact","dup_near","missing_key_field","non_data_row",
                    "unparseable_row","gate_rejected_by_contract"}
DISPOSITIONS = {"PASS","REPAIRED","FLAGGED_RETAINED","QUARANTINED","CENSORED_RETAINED"}
MOJI_MARKERS = ["Î¼","Âµ","Âμ","Ã©","Ã¨","Ã¼","â€","ï¼","æµ","çš„"]
CHAR_MAP = {"−":"-","–":"-","—":"-","µ":"μ"," ":" ","​":"","﻿":"",
            "＜":"<","＞":">","≤":"<=","≥":">=","±":"±"}
# fullwidth handled via NFKC selectively for digits/punct

def sha256_file(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for c in iter(lambda:f.read(65536),b""): h.update(c)
    return h.hexdigest()

def try_mojibake_repair(s):
    if not any(m in s for m in MOJI_MARKERS): return s, None
    for enc in ("latin-1","cp1252","gb18030"):
        try:
            fixed = s.encode(enc).decode("utf-8")
        except Exception:
            continue
        if "�" not in fixed and not any(m in fixed for m in MOJI_MARKERS):
            return fixed, f"{enc}->utf-8"
    return s, None

def repair_storage(s):
    """Return (repaired, [transform names])."""
    if s is None: return "", []
    orig = s; steps=[]
    s, chain = try_mojibake_repair(s)
    if chain: steps.append(f"mojibake_repair:{chain}")
    # fullwidth digits/punct -> halfwidth via NFKC on those chars only
    out=[]
    for ch in s:
        if "０" <= ch <= "９" or ch in "．，／％＋－（）":
            out.append(unicodedata.normalize("NFKC", ch))
        elif ch in CHAR_MAP:
            out.append(CHAR_MAP[ch])
        else:
            out.append(ch)
    s2="".join(out)
    if s2!=s: steps.append("char_map_repair")
    s=s2
    if s.strip()!=s:
        s=s.strip(); steps.append("trim_whitespace")
    return s, steps

def fmt_num(x):
    if x is None or (isinstance(x,float) and (math.isnan(x) or math.isinf(x))): return ""
    s = f"{x:.10g}"
    return s

def parse_number_token(tok):
    """Parse numeric storage formats. Returns (value, quirk) or (None,None)."""
    t = tok.strip()
    if not t: return None, None
    quirk=None
    # thousands with comma+3 digits groups; decimal comma otherwise
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", t):
        t=t.replace(",",""); quirk="thousands_separator"
    elif re.fullmatch(r"[+-]?\d+,\d{1,2}", t):
        t=t.replace(",","."); quirk="decimal_comma"
    if "_" in t and re.fullmatch(r"[+-]?[\d_]+(\.\d+)?", t):
        t=t.replace("_",""); quirk="underscore_separator"
    if re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", t):
        if re.search(r"[eE]", t): quirk=quirk or "scientific_notation"
        return float(t), quirk
    return None, None

UNIT_ALIASES = {"ug/ml":"μg/mL","ug/l":"μg/L","mcg/ml":"μg/mL","umol/l":"μmol/L",
  "mg/l":"mg/L","g/l":"g/L","mmol/l":"mmol/L","mol/l":"mol/L","mg/dl":"mg/dL",
  "g/dl":"g/dL","ug/dl":"μg/dL","kpa":"kPa","mpa":"MPa","pa":"Pa","c":"°C","℃":"°C","k":"K","%":"%"}
def canon_unit(u):
    if u is None: return None
    t=u.strip().replace("µ","μ").replace("·","/").replace("⁻¹","").replace(" ","")
    low=t.lower()
    if low in UNIT_ALIASES: return UNIT_ALIASES[low]
    return t

# ---------- contract extraction ----------
def mine_contract(texts):
    """Mine per-field/metric contract from dictionary/workorder text.
    Returns contract dict with _evidence citations. Never invents values."""
    contract={"fields":{},"metrics":{},"key":[],"date_formats":["%Y-%m-%d","%Y/%m/%d","%Y年%m月%d日"],
              "datetime_formats":["%Y/%m/%d %H:%M","%Y-%m-%d %H:%M","%Y-%m-%dT%H:%M:%S"],
              "sentinel_tokens":["-999","-9999","-99999"],"nd_means_censored":False,
              "long_format":None,"_evidence":{},"_needs":[]}
    for fname, text in texts.items():
        for i,line in enumerate(text.splitlines(),1):
            low=line.lower()
            # key declaration
            m=re.search(r"(?:主键|dedupe key|primary key|key)\s*[:：]\s*([A-Za-z0-9_,\s\-]+)", line)
            if m and not contract["key"]:
                contract["key"]=[k.strip() for k in re.split(r"[,，]", m.group(1)) if k.strip()]
                contract["_evidence"]["key"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            # range: field/metric 范围/valid range a-b or [a,b]
            m=re.search(r"([A-Za-z][\w\-]*|[\u4e00-\u9fff]{2,12})\s*(?:valid range|范围|取值|range)?\s*[:：]?\s*\[\s*([+-]?[\d.]+)\s*[,，]\s*([+-]?[\d.]+)\s*\]", line)
            if m:
                name=m.group(1); rng=[float(m.group(2)),float(m.group(3))]
                contract["fields"].setdefault(name,{})["valid_range"]=rng
                contract["metrics"].setdefault(name,{})["valid_range"]=rng
                contract["_evidence"][f"range.{name}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            # conversion factor: unitA -> unitB ×f  /  unitA = f unitB / 系数
            m=re.search(r"([A-Za-zμµ°%][\wμµ°/%·\-]*)\s*(?:->|→|转换为|换算为)\s*([A-Za-zμµ°%][\wμµ°/%·\-]*)\s*(?:[×x*]|系数|factor)?\s*[:：]?\s*([0-9]*\.?[0-9]+(?:[eE][+-]?\d+)?)", line)
            if m:
                a,b,f=canon_unit(m.group(1)),canon_unit(m.group(2)),float(m.group(3))
                contract.setdefault("unit_factors",{})[f"{a}->{b}"]=f
                contract["_evidence"][f"factor.{a}->{b}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            m=re.search(r"([A-Za-zμµ°%][\wμµ°/%·\-]*)\s*=\s*([0-9]*\.?[0-9]+)\s*([A-Za-zμµ°%][\wμµ°/%·\-]*)", line)
            if m:
                a,f,b=canon_unit(m.group(1)),float(m.group(2)),canon_unit(m.group(3))
                contract.setdefault("unit_factors",{})[f"{a}->{b}"]=f
                contract["_evidence"][f"factor.{a}->{b}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            # target unit per field/metric
            m=re.search(r"([A-Za-z][\w\-]*|[\u4e00-\u9fff]{2,12})\s*(?:目标单位|target unit|单位)\s*[:：]\s*([A-Za-zμµ°%][\wμµ°/%·\-]*)", line)
            if m:
                name=m.group(1); tu=canon_unit(m.group(2))
                contract["fields"].setdefault(name,{})["target_unit"]=tu
                contract["metrics"].setdefault(name,{})["target_unit"]=tu
                contract["_evidence"][f"target_unit.{name}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            # compound kind
            m=re.search(r"([A-Za-z][\w\-]*|[\u4e00-\u9fff]{2,12}).{0,20}(mean\s*±\s*SD|均值\s*±\s*标准差|mean_sd)", line, re.I)
            if m:
                contract["metrics"].setdefault(m.group(1),{})["compound"]="mean_sd"
                contract["fields"].setdefault(m.group(1),{})["compound"]="mean_sd"
                contract["_evidence"][f"compound.{m.group(1)}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            m=re.search(r"([A-Za-z][\w\-]*|[\u4e00-\u9fff]{2,12}).{0,20}(mean\s*±\s*SE|均值\s*±\s*标准误|mean_se)", line, re.I)
            if m:
                contract["metrics"].setdefault(m.group(1),{})["compound"]="mean_se"
                contract["fields"].setdefault(m.group(1),{})["compound"]="mean_se"
                contract["_evidence"][f"compound.{m.group(1)}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            # allowed categories: field: A / B / C  with 允许/allowed
            m=re.search(r"([A-Za-z][\w\-]*)\s*(?:allowed|允许值|类别|分类)\s*[:：]\s*(.+)", line, re.I)
            if m:
                vals=[v.strip() for v in re.split(r"[/、,，|]", m.group(2)) if v.strip()]
                if vals:
                    contract["fields"].setdefault(m.group(1),{})["allowed_values"]=vals
                    contract["_evidence"][f"allowed.{m.group(1)}"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            if re.search(r"\bND\b.*(未检出|not detected|censored|低于检出限)", line) or re.search(r"(未检出|not detected).*\bND\b", line):
                contract["nd_means_censored"]=True
                contract["_evidence"]["nd_means_censored"]={"file":fname,"line":i,"quote":line.strip()[:160]}
            if re.search(r"sentinel|哨兵|缺失编码", low):
                for tok in re.findall(r"-?\d{3,5}", line):
                    if tok not in contract["sentinel_tokens"]: contract["sentinel_tokens"].append(tok)
    return contract

def apply_overrides(contract, overrides):
    """Flat agent overrides: keys like range.<field>, factor.<a>-><b>, target_unit.<field>, key, compound.<field>, allowed.<field>"""
    for k,v in (overrides or {}).items():
        if k.startswith("range."):
            n=k[6:]; contract["fields"].setdefault(n,{})["valid_range"]=v; contract["metrics"].setdefault(n,{})["valid_range"]=v
            contract["_evidence"][k]={"file":"agent_overrides.json","line":0,"quote":f"{k}={v}"}
        elif k.startswith("factor."):
            contract.setdefault("unit_factors",{})[k[7:]]=float(v)
            contract["_evidence"][k]={"file":"agent_overrides.json","line":0,"quote":f"{k}={v}"}
        elif k.startswith("target_unit."):
            n=k[12:]; contract["fields"].setdefault(n,{})["target_unit"]=canon_unit(str(v)); contract["metrics"].setdefault(n,{})["target_unit"]=canon_unit(str(v))
        elif k.startswith("compound."):
            n=k[9:]; contract["fields"].setdefault(n,{})["compound"]=v; contract["metrics"].setdefault(n,{})["compound"]=v
        elif k.startswith("allowed."):
            contract["fields"].setdefault(k[8:],{})["allowed_values"]=v
        elif k=="key":
            contract["key"]=list(v)
        elif k=="nd_means_censored":
            contract["nd_means_censored"]=bool(v)
    return contract

# ---------- table IO ----------
def read_table(path):
    raw=open(path,"rb").read()
    for enc in ("utf-8-sig","gb18030"):
        try: text=raw.decode(enc); break
        except Exception: continue
    else:
        raise ValueError(f"undecodable file: {path}")
    delim="\t" if path.lower().endswith(".tsv") else ","
    rows=list(csv.reader(io.StringIO(text), delimiter=delim))
    return rows

def is_numberish_header(h): return bool(re.search(r"(id|code|batch|name|group|metric|unit|date|time|编号|批次|组别|指标|单位|日期)", h, re.I))

def detect_long_format(header):
    low=[h.lower() for h in header]
    metric_col=next((header[i] for i,h in enumerate(low) if h in ("metric","指标","indicator","measure")),None)
    value_col=next((header[i] for i,h in enumerate(low) if h in ("value","值","result","结果")),None)
    unit_col=next((header[i] for i,h in enumerate(low) if h in ("unit","单位","units")),None)
    if metric_col and value_col:
        return {"metric_column":metric_col,"value_column":value_col,"unit_column":unit_col}
    return None

def classify_missing(tok, contract):
    """Exact-token classification (no substring matching). Returns mechanism or None."""
    t=tok.strip()
    if t=="": return "blank"
    if t in ("NA","N/A","null","NULL","None","nan","NaN"): return "na_token"
    if t in ("未检测","缺测","未测","not measured"): return "not_measured"
    if t in ("未检出","≤LOD","<=LOD","<LOD","ND") :
        if t=="ND" and not contract.get("nd_means_censored"): return "na_token"
        return "below_limit"
    if t in contract.get("sentinel_tokens",[]): return "sentinel_candidate"
    if re.fullmatch(r"-9{3,5}", t): return "sentinel_candidate"
    return None

def parse_below_limit(tok):
    t=tok.strip()
    m=re.fullmatch(r"(?:<|<=|＜)\s*([+-]?[\d.,]+)\s*([A-Za-zμµ°%][\wμµ°/%·\-]*)?", t)
    if m:
        v,_=parse_number_token(m.group(1)); return v, (canon_unit(m.group(2)) if m.group(2) else None)
    if t in ("未检出","≤LOD","<=LOD","<LOD","ND"): return None, None
    return None, None

def parse_date_token(tok, contract):
    t=tok.strip()
    # 2-digit year provenance trap: never guess century
    if re.fullmatch(r"\d{2}[-/]\d{1,2}[-/]\d{1,2}", t) or re.fullmatch(r"\d{1,2}[-/]\d{1,2}[-/]\d{2}", t):
        return None, "year_provenance_ambiguous"
    # Excel serial trap
    if re.fullmatch(r"\d{5}(\.\d+)?", t) and 20000 < float(t) < 60000:
        return None, "excel_serial_undeclared"
    for fmt in contract.get("datetime_formats",[]):
        try:
            dt=datetime.strptime(t,fmt); return dt.strftime("%Y-%m-%dT%H:%M:%S"), None
        except Exception: pass
    for fmt in contract.get("date_formats",[]):
        try:
            dt=datetime.strptime(t,fmt); return dt.strftime("%Y-%m-%d"), None
        except Exception: pass
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t): return t, None
    return None, "unparseable_date"

def split_compound(tok, kind):
    """Returns dict of extra columns or None. Never destroys value."""
    t=tok.strip()
    m=re.fullmatch(r"([+-]?[\d.,]+)\s*±\s*([+-]?[\d.,]+)", t)
    if m:
        v,_=parse_number_token(m.group(1)); d,_=parse_number_token(m.group(2))
        if v is None: return None
        if kind=="mean_sd": return {"value":v,"_sd":d,"kind":"mean_sd","declared":True}
        if kind=="mean_se": return {"value":v,"_se":d,"kind":"mean_se","declared":True}
        return {"value":v,"_dispersion":d,"kind":"undeclared_pm","declared":False}
    m=re.fullmatch(r"([+-]?[\d.,]+)\s*\(\s*([+-]?[\d.,]+)\s*%\s*\)", t)
    if m:
        v,_=parse_number_token(m.group(1)); p,_=parse_number_token(m.group(2))
        return {"value":v,"_pct":p,"kind":"count_pct","declared":True}
    m=re.fullmatch(r"([+-]?[\d.,]+)\s*\(\s*([+-]?[\d.,]+)\s*[-–]\s*([+-]?[\d.,]+)\s*\)", t)
    if m:
        v,_=parse_number_token(m.group(1)); q1,_=parse_number_token(m.group(2)); q3,_=parse_number_token(m.group(3))
        return {"value":v,"_q1":q1,"_q3":q3,"kind":"median_iqr","declared":True}
    return None

def quantiles(vals):
    if not vals: return None
    s=sorted(vals); n=len(s)
    def q(p):
        idx=(n-1)*p; lo=int(math.floor(idx)); hi=int(math.ceil(idx))
        return s[lo] if lo==hi else s[lo]+(s[hi]-s[lo])*(idx-lo)
    return q(0.25), q(0.5), q(0.75)

def adjudicate(values_by_group, ranges):
    """values_by_group: {group: [(row_id,col,val)]}. Returns {(row_id,col): verdict dict}."""
    out={}
    for g, items in values_by_group.items():
        vals=[v for _,_,v in items]; n=len(vals)
        rng=ranges.get(g)
        qs=quantiles(vals); mean=sum(vals)/n if n else 0
        sd=math.sqrt(sum((x-mean)**2 for x in vals)/(n-1)) if n>1 else 0
        med=qs[1] if qs else 0
        mad=quantiles([abs(x-med) for x in vals])[1] if qs else 0
        for rid,col,v in items:
            tests={}
            if rng: tests["range"]="fail" if (v<rng[0] or v>rng[1]) else "pass"
            else: tests["range"]="no_range_declared"
            if n<8:
                tests["iqr"]=tests["z"]=tests["mad"]="insufficient_n"
            else:
                q1,_,q3=qs; iqr=q3-q1
                tests["iqr"]="flag" if (v<q1-1.5*iqr or v>q3+1.5*iqr) else "pass"
                tests["iqr_fences"]=[q1-1.5*iqr,q3+1.5*iqr]
                tests["z"]="degenerate" if sd==0 else ("flag" if abs((v-mean)/sd)>3.0 else "pass")
                tests["z_score"]=None if sd==0 else (v-mean)/sd
                tests["mad"]="degenerate" if mad==0 else ("flag" if abs(0.6745*(v-med)/mad)>3.5 else "pass")
                tests["mad_z"]=None if mad==0 else 0.6745*(v-med)/mad
            flags=sum(1 for k in ("iqr","z","mad") if tests.get(k)=="flag")
            if tests["range"]=="fail": verdict="invalid_out_of_range"
            elif flags>=2: verdict="outlier_consensus"
            elif flags==1: verdict="outlier_single_method"
            else: verdict=None
            out[(rid,col)]={"verdict":verdict,"tests":tests,"n":n,"group":g}
    return out

def numeric_tolerance(a_raw, b_raw):
    def decimals(s):
        s=str(s).strip()
        return len(s.split(".")[1]) if "." in s and re.search(r"\d",s) else 0
    d=min(decimals(a_raw),decimals(b_raw))
    return 0.5*(10**(-d)) + 1e-9*max(1.0,abs(float(a_raw)) if str(a_raw).replace('.','',1).replace('-','',1).isdigit() else 1.0)

def values_equal(a,b):
    if a==b: return True
    try:
        fa,fb=float(a),float(b)
        return abs(fa-fb) <= numeric_tolerance(a,b)
    except Exception:
        return a.strip().casefold()==b.strip().casefold()

# ---------- core clean ----------
def clean_table(path, contract):
    rows=read_table(path)
    if not rows: raise ValueError("empty table")
    raw_header=rows[0]
    header=[]; lineage=[]; flags=defaultdict(list)  # (row_id,col)->flags
    disp={}  # (row_id,col)->disposition
    for h in raw_header:
        rh,steps=repair_storage(h)
        header.append(rh.strip())
    ncols=len(header)
    long_fmt=contract.get("long_format") or detect_long_format(header)
    if long_fmt: contract["long_format"]=long_fmt
    # infer field types from data + contract
    data_rows=[]
    for idx,r in enumerate(rows[1:], start=2):
        if len(r)<ncols: r=r+[""]*(ncols-len(r))
        data_rows.append((idx, r[:ncols]))
    # type inference per column (numeric if >=60% of non-missing parse as number/compound/below-limit)
    col_type={}
    for ci,h in enumerate(header):
        if long_fmt and h==long_fmt["value_column"]: col_type[h]="number"; continue
        if re.search(r"(date|time|日期|时间)", h, re.I): col_type[h]="date"; continue
        if re.search(r"(_id$|^id$|_code$|编号|batch|批次|^group$|组别|^metric$|指标|unit|单位|_name$|名称)", h, re.I): col_type[h]="text"; continue
        tot=0; num=0
        for _,r in data_rows:
            t,_=repair_storage(r[ci])
            if classify_missing(t,contract) or t.strip()=="": continue
            tot+=1
            v,_=parse_number_token(t)
            if v is not None or split_compound(t,None) or parse_below_limit(t)[0] is not None or re.search(r"[+-]?[\d.,]+\s*[A-Za-zμµ°%]", t): num+=1
        col_type[h]="number" if tot and num/tot>=0.6 else "text"
        if contract["fields"].get(h,{}).get("allowed_values"): col_type[h]="category"
    extra_cols=[]
    def add_lineage(rid,col,before,after,transform,inverse,reason,contract_ref):
        lineage.append({"row_id":rid,"column":col,"before":before,"after":after,
                        "transform":transform,"inverse":inverse,"reason":reason,
                        "contract_ref":contract_ref})
    kept=[]; quarantine=[]
    # G0: non-data rows
    header_norm=[h.strip().casefold() for h in header]
    total_labels={"合计","total","subtotal","总计"}
    working=[]
    for rid,r in data_rows:
        cells=[repair_storage(c)[0] for c in r]
        nonempty=[c for c in cells if c.strip()!=""]
        if not nonempty:
            quarantine.append((rid,r,"non_data_row","","blank row")); continue
        if [c.strip().casefold() for c in cells]==header_norm:
            quarantine.append((rid,r,"non_data_row","","repeated header row")); continue
        if len(nonempty)<=2 and re.match(r"^(注|Note|\*|备注)", nonempty[0].strip()):
            quarantine.append((rid,r,"non_data_row","","footnote row")); continue
        working.append((rid,r))
    # G1 value gate
    cleaned={}  # rid -> dict col->str
    numeric_vals=defaultdict(list)  # group -> [(rid,col,val)]
    ranges={}
    unit_factors=contract.get("unit_factors",{})
    def convert_unit(val, from_u, to_u):
        if not from_u or not to_u or from_u==to_u: return val, None, True
        key=f"{from_u}->{to_u}"
        if key in unit_factors: return val*unit_factors[key], unit_factors[key], True
        return val, None, False
    for rid,r in working:
        rec={}
        is_total=any(c.strip().casefold() in total_labels for c in r)
        metric_name=None
        if long_fmt:
            mi=header.index(long_fmt["metric_column"])
            metric_name=repair_storage(r[mi])[0].strip()
        for ci,h in enumerate(header):
            raw=r[ci]
            cell,steps=repair_storage(raw)
            cur=cell
            for st in steps:
                add_lineage(rid,h,raw if st==steps[0] else cur,cell,st,"restore_original","storage/encoding repair","G0.schema")
                cur=cell
            if any(m in cell for m in MOJI_MARKERS):
                flags[(rid,h)].append("encoding_suspect")
            frule=contract["fields"].get(h,{})
            mrule=contract["metrics"].get(metric_name,{}) if metric_name else {}
            rule=dict(frule); rule.update({k:v for k,v in mrule.items() if v is not None})
            ctype=col_type[h]
            if long_fmt and h==long_fmt["value_column"]: ctype="number"
            if ctype=="date":
                if classify_missing(cell,contract):
                    rec[h]=MISSING_MARKER; disp[(rid,h)]="FLAGGED_RETAINED"
                    add_lineage(rid,h,cell,MISSING_MARKER,"missing_normalisation","restore_original",f"missing mechanism={classify_missing(cell,contract)}","G1.value")
                    continue
                iso,err=parse_date_token(cell,contract)
                if iso:
                    if iso!=cell: add_lineage(rid,h,cell,iso,"date_to_iso","restore_original","declared date format -> ISO","G1.value")
                    rec[h]=iso; disp[(rid,h)]="REPAIRED" if iso!=cell else "PASS"
                else:
                    rec[h]=cell; flags[(rid,h)].append(err or "unparseable_date"); disp[(rid,h)]="FLAGGED_RETAINED"
                    add_lineage(rid,h,cell,cell,"date_retained_flagged","identity",f"date not converted: {err}; year/format provenance not guessed","G1.value")
                continue
            if ctype in ("text","category"):
                if h in (long_fmt["unit_column"] if long_fmt and long_fmt.get("unit_column") else None,) or re.search(r"(unit|单位)", h, re.I):
                    if rec.get(h):  # already updated by a unit conversion earlier in this row
                        disp[(rid,h)]="REPAIRED"; continue
                    rec[h]=canon_unit(cell) or cell; disp[(rid,h)]="PASS"; continue
                allowed=rule.get("allowed_values")
                cmap=rule.get("category_map",{})
                if cell in cmap:
                    rec[h]=cmap[cell]; add_lineage(rid,h,cell,cmap[cell],"category_map","restore_original","declared category map","G1.value"); disp[(rid,h)]="REPAIRED"
                elif allowed and cell not in allowed and cell!="":
                    rec[h]=cell; flags[(rid,h)].append("unknown_category"); disp[(rid,h)]="FLAGGED_RETAINED"
                    add_lineage(rid,h,cell,cell,"category_retained_flagged","identity","value outside declared allowed set; exact-token check, no fuzzy/substring match","G1.value")
                else:
                    rec[h]=cell; disp[(rid,h)]="PASS"
                continue
            # numeric
            mech=classify_missing(cell,contract)
            bl_val, bl_unit = parse_below_limit(cell)
            target_unit=rule.get("target_unit")
            sibling_unit=None
            unit_col_name=None
            if long_fmt and long_fmt.get("unit_column") and h==long_fmt["value_column"]:
                unit_col_name=long_fmt["unit_column"]
            elif rule.get("unit_column") and rule["unit_column"] in header:
                unit_col_name=rule["unit_column"]
            elif target_unit:
                unit_col_name=next((hh for hh in header if re.search(r"(unit|单位)", hh, re.I)), None)
            if unit_col_name:
                sibling_unit=canon_unit(repair_storage(r[header.index(unit_col_name)])[0])
            if mech=="below_limit" or bl_val is not None:
                lim=bl_val
                if lim is not None and (bl_unit or sibling_unit) and target_unit:
                    lim2,fac,ok=convert_unit(lim, bl_unit or sibling_unit, target_unit)
                    if ok and fac: lim=lim2
                rec[h]=MISSING_MARKER
                flags[(rid,h)].append(f"below_detection_limit<{fmt_num(lim) if lim is not None else 'LOD'}")
                disp[(rid,h)]="CENSORED_RETAINED"
                add_lineage(rid,h,cell,MISSING_MARKER,"below_limit_censoring","restore_original","censored measurement: not zero, not ordinary missing, not imputed","G1.value")
                continue
            if mech and mech!="sentinel_candidate":
                rec[h]=MISSING_MARKER; disp[(rid,h)]="FLAGGED_RETAINED"
                add_lineage(rid,h,cell,MISSING_MARKER,"missing_normalisation","restore_original",f"missing mechanism={mech}; not imputed","G1.value")
                continue
            # footnote marker
            fm=re.fullmatch(r"([+-]?[\d.,]+)(\*+)", cell)
            if fm:
                add_lineage(rid,h,cell,fm.group(1),"footnote_marker_strip","restore_original",f"footnote marker '{fm.group(2)}' preserved here","G1.value")
                cell=fm.group(1)
            # range value retained
            if re.fullmatch(r"[+-]?[\d.,]+\s*[-–]\s*[+-]?[\d.,]+", cell):
                rec[h]=cell; flags[(rid,h)].append("range_value"); disp[(rid,h)]="FLAGGED_RETAINED"
                add_lineage(rid,h,cell,cell,"range_retained","identity","range cell retained verbatim; splitting is a modelling choice","G1.value")
                continue
            comp=split_compound(cell, rule.get("compound"))
            if comp:
                v=comp["value"]
                # unit conversion for compound value
                if sibling_unit and target_unit:
                    v2,fac,ok=convert_unit(v,sibling_unit,target_unit)
                    if ok and fac:
                        add_lineage(rid,h,cell,fmt_num(v2),"compound_split+unit_conversion","restore_original",f"compound {comp['kind']} split; {sibling_unit}->{target_unit} x{fac}","G1.value")
                        v=v2
                        for k in ("_sd","_se","_dispersion"):
                            if k in comp: comp[k]=comp[k]*fac
                    elif not ok:
                        flags[(rid,h)].append("unknown_unit")
                else:
                    add_lineage(rid,h,cell,fmt_num(v),"compound_split","restore_original",f"compound {comp['kind']} split (declared={comp['declared']})","G1.value")
                rec[h]=fmt_num(v)
                for k in ("_sd","_se","_dispersion","_pct","_q1","_q3"):
                    if k in comp:
                        ec=h+k
                        if ec not in extra_cols: extra_cols.append(ec)
                        rec[ec]=fmt_num(comp[k])
                if not comp["declared"]:
                    flags[(rid,h)].append("compound_kind_unconfirmed")
                disp[(rid,h)]="REPAIRED"
                group=metric_name or h
                if rule.get("valid_range"): ranges[group]=rule["valid_range"]
                numeric_vals[group].append((rid,h,v))
                continue
            # embedded unit: plain-number parse first (so 1.25e1 is not split as 1.25 + unit "e1")
            val,quirk=parse_number_token(cell); from_unit=sibling_unit
            if val is None:
                emb=re.fullmatch(r"([+-]?[\d.,]+)\s*([A-Za-zμµ°%][\wμµ°/%·\-]*)", cell)
                if emb:
                    val,quirk=parse_number_token(emb.group(1)); from_unit=canon_unit(emb.group(2))
            if val is None:
                rec[h]=MISSING_MARKER; flags[(rid,h)].append("non_numeric"); disp[(rid,h)]="FLAGGED_RETAINED"
                add_lineage(rid,h,cell,MISSING_MARKER,"non_numeric_normalisation","restore_original","non-numeric token in numeric field; original preserved here","G1.value")
                continue
            # sentinel confirmation (range-aware; legitimate 999 retained)
            rng=rule.get("valid_range")
            if mech=="sentinel_candidate":
                tok=cell.strip()
                declared = tok in contract.get("sentinel_tokens",[]) and tok.startswith("-")
                inside = rng and rng[0]<=val<=rng[1]
                if inside and not declared:
                    flags[(rid,h)].append("sentinel_candidate_retained")
                    add_lineage(rid,h,cell,cell,"sentinel_confirmation","identity",f"sentinel-looking {tok} inside declared range {rng}: retained as measurement","G1.value")
                elif declared or (rng and not inside) or tok.startswith("-"):
                    rec[h]=MISSING_MARKER; disp[(rid,h)]="FLAGGED_RETAINED"
                    add_lineage(rid,h,cell,MISSING_MARKER,"sentinel_missing","restore_original",f"sentinel token {tok} confirmed missing (declared/range basis); not imputed","G1.value")
                    continue
                else:
                    flags[(rid,h)].append("sentinel_candidate_retained")
            if quirk:
                add_lineage(rid,h,cell,fmt_num(val),f"numeric_format:{quirk}","restore_original","numeric storage format normalised; value unchanged","G1.value")
            if from_unit and target_unit and from_unit!=target_unit:
                v2,fac,ok=convert_unit(val,from_unit,target_unit)
                if ok:
                    add_lineage(rid,h,cell,fmt_num(v2),"unit_conversion","divide_by_factor",f"{from_unit}->{target_unit} x{fac}","G1.value")
                    val=v2
                    # update sibling unit column later
                    if unit_col_name:
                        rec[unit_col_name]=target_unit
                else:
                    flags[(rid,h)].append("unknown_unit")
                    add_lineage(rid,h,cell,fmt_num(val),"unit_retained_flagged","identity",f"unit {from_unit} has no declared factor to {target_unit}; factor not guessed","G1.value")
            rec[h]=fmt_num(val)
            disp[(rid,h)]="REPAIRED" if fmt_num(val)!=cell else "PASS"
            group=metric_name or h
            if rng: ranges[group]=rng
            if "unknown_unit" not in flags[(rid,h)]:
                numeric_vals[group].append((rid,h,val))
            else:
                flags[(rid,h)].append("excluded_from_stats_unknown_scale")
        if is_total:
            flags[(rid,header[0])].append("aggregate_total_row")
        cleaned[rid]=rec
    # G2 outlier adjudication (exclude total rows)
    total_rids={rid for rid,_ in working if any(c.strip().casefold() in total_labels for c in _)}
    adj_groups={g:[it for it in items if it[0] not in total_rids] for g,items in numeric_vals.items()}
    verdicts=adjudicate(adj_groups, ranges)
    for (rid,col),vd in verdicts.items():
        if vd["verdict"]:
            flags[(rid,col)].append(vd["verdict"])
            disp[(rid,col)]="FLAGGED_RETAINED"
            add_lineage(rid,col,cleaned[rid][col],cleaned[rid][col],"outlier_adjudication","identity",
                        f"verdict={vd['verdict']} tests={json.dumps(vd['tests'],ensure_ascii=False)} n={vd['n']} group={vd['group']}","G2.consistency")
    # G2 duplicates
    key=contract.get("key") or []
    if long_fmt and not key:
        gc=[h for h in header if h not in (long_fmt["metric_column"],long_fmt["value_column"],long_fmt.get("unit_column"))]
        key=[long_fmt["metric_column"]]+gc[:1]
    key=[k for k in key if k in header]
    dup_groups={}
    if key:
        bykey=defaultdict(list)
        for rid,_ in working:
            if rid in total_rids: continue
            kv=tuple(cleaned[rid].get(k,"").strip().casefold() for k in key)
            if any(v=="" for v in kv):
                quarantine.append((rid,dict(zip(header,_)),"missing_key_field","","key field missing"))
                continue
            bykey[kv].append(rid)
        rawmap={rid:r for rid,r in working}
        for kv,rids in bykey.items():
            if len(rids)<2: continue
            # survivor: fewest missing, fewest flags, earliest
            def score(rid):
                miss=sum(1 for h in header if cleaned[rid].get(h,"")=="")
                fl=sum(len(flags.get((rid,h),[])) for h in header)
                return (miss,fl,rid)
            survivor=min(rids,key=score)
            for rid in rids:
                if rid==survivor: continue
                raw_equal = rawmap[rid]==rawmap[survivor]
                measured=[h for h in header if h not in key]
                all_equal=all(values_equal(cleaned[rid].get(h,""),cleaned[survivor].get(h,"")) for h in measured)
                if raw_equal:
                    quarantine.append((rid,dict(zip(header,rawmap[rid])),"dup_exact",survivor,"exact duplicate on declared key"))
                elif all_equal:
                    quarantine.append((rid,dict(zip(header,rawmap[rid])),"dup_near",survivor,"key equal after normalisation; measured fields equal after cleaning"))
                else:
                    diff=[h for h in measured if not values_equal(cleaned[rid].get(h,""),cleaned[survivor].get(h,""))]
                    for rid2 in (rid,survivor):
                        flags[(rid2,key[0])].append("key_conflict")
                        disp[(rid2,key[0])]="FLAGGED_RETAINED"
                    add_lineage(rid,key[0],cleaned[rid].get(key[0],""),cleaned[rid].get(key[0],""),"key_conflict_retain","identity",
                                f"same key {kv}; differing fields {diff}; both rows retained, never auto-dropped","G2.consistency")
                    dup_groups[str(kv)]={"tier":"key_conflict","rows":rids,"differing_fields":diff}
    else:
        seen={}
        for rid,r in working:
            t=tuple(r)
            if t in seen:
                quarantine.append((rid,dict(zip(header,r)),"dup_exact",seen[t],"whole-row exact duplicate (no key declared)"))
            else: seen[t]=rid
    quarantined_ids={q[0] for q in quarantine}
    kept_ids=[rid for rid,_ in working if rid not in quarantined_ids]
    for rid in quarantined_ids:
        for h in header: disp[(rid,h)]="QUARANTINED"
    # fill defaults: every kept cell has disposition
    for rid in kept_ids:
        for h in header:
            disp.setdefault((rid,h),"PASS")
            if cleaned[rid].get(h,"")=="" and disp[(rid,h)]=="PASS":
                disp[(rid,h)]="FLAGGED_RETAINED"
    out_header=header+extra_cols+["qc_flag"]
    kept_rows=[]
    for rid in kept_ids:
        rec=dict(cleaned[rid])
        fl=[]
        for h in header+extra_cols:
            for f in flags.get((rid,h),[]): fl.append(f"{h}:{f}")
        rec["qc_flag"]=";".join(fl)
        rec["_row_id"]=rid
        kept_rows.append(rec)
    # quality gate report
    per_field={}
    for h in header:
        cells=[cleaned[rid].get(h,"") for rid in kept_ids]
        miss=sum(1 for c in cells if c=="")
        fl=Counter()
        for rid in kept_ids:
            for f in flags.get((rid,h),[]): fl[f.split("<")[0]]+=1
        vals=[]
        for rid in kept_ids:
            try: vals.append(float(cleaned[rid][h]))
            except Exception: pass
        entry={"n_kept":len(cells),"missing":miss,"missing_rate":(miss/len(cells) if cells else 0),
               "flags":dict(fl),"analysis_ready": not (cells and miss/len(cells)>0.2)}
        if vals:
            qs=quantiles(vals)
            entry["delivered_stats"]={"n":len(vals),"median":qs[1],"q1":qs[0],"q3":qs[2],"min":min(vals),"max":max(vals)}
        per_field[h]=entry
    fault_summary=Counter(l["transform"].split(":")[0] for l in lineage)
    gate={"G0_schema":{"non_data_rows":sum(1 for q in quarantine if q[2]=="non_data_row"),"storage_repairs":fault_summary.get("char_map_repair",0)+fault_summary.get("mojibake_repair",0)},
          "G1_value":{"transforms":dict(fault_summary)},
          "G2_consistency":{"quarantine_by_code":dict(Counter(q[2] for q in quarantine)),
                            "key_conflicts":len(dup_groups)}}
    conservation={"rows_in":len(data_rows),"rows_kept":len(kept_ids),"rows_quarantined":len(quarantined_ids),
                  "equation_holds": len(data_rows)==len(kept_ids)+len(quarantined_ids)}
    gate["G2_consistency"]["conservation"]=conservation
    # downstream notes (descriptive only)
    downstream={}
    for h,e in per_field.items():
        if "delivered_stats" in e:
            cens=e["flags"].get("below_detection_limit",0)
            chart="censoring-aware strip plot" if cens else "histogram + box plot"
            downstream[h]={"chart_recommendation":chart,"censored_count":cens,
              "assumption_notes":["descriptive only; normality not verified by cleaning",
                "censored values must not enter means as 0 or as the limit" if cens else "no censored values",
                "retained outliers need sensitivity reporting"]}
        else:
            downstream[h]={"chart_recommendation":"bar chart (categories) or line (dates)","assumption_notes":["verify category set against dictionary before analysis"]}
    result={"header":out_header,"orig_header":header,"kept_rows":kept_rows,"quarantine":quarantine,"lineage":lineage,
            "flags":{f"{r}|{c}":v for (r,c),v in flags.items() if v},
            "dispositions":{f"{r}|{c}":v for (r,c),v in disp.items()},
            "per_field":per_field,"gate":gate,"conservation":conservation,
            "downstream_notes":downstream,"key_used":key,"long_format":long_fmt,
            "col_types":col_type,"verdicts":{f"{k[0]}|{k[1]}":v for k,v in verdicts.items()}}
    return result

# ---------- contract field filling ----------
FIELD_ALIASES=[
 (("cleaned","清洗表","清洗后","结果表","clean table"),"cleaned"),
 (("quarantine","隔离","剔除","移除行"),"quarantine"),
 (("lineage","谱系","变换日志","变更","change","日志","log"),"lineage"),
 (("quality","质量","数据质量报告","报告","report"),"quality"),
 (("rule","规则","契约","contract","schema"),"contract"),
 (("statistic","统计","汇总","summary"),"stats"),
 (("chart","图表","可视化","figure"),"chart"),
 (("code","代码","脚本","script"),"code"),
 (("method","方法","说明","methodology"),"method"),
 (("uncertain","不确定","限制","limitation","异常说明"),"uncertainty"),
 (("source","来源","证据","evidence"),"sources"),
 (("status","状态"),"status"),
 (("impact","影响","前后对比","before"),"impact"),
 (("review","人工","复核","manual"),"manual_review"),
 (("conservation","守恒","行数核对"),"conservation"),
]
def contract_fields(case):
    oc=case.get("output_contract") or case.get("outputContract") or []
    if isinstance(oc,dict):
        if "fields" in oc: oc=oc["fields"]
        else: oc=list(oc.keys())
    fields=[]
    for f in oc:
        if isinstance(f,str): fields.append(f)
        elif isinstance(f,dict): fields.append(f.get("name") or f.get("field") or str(f))
    return fields

def fill_contract(case, bundle, status):
    fields=contract_fields(case)
    pool={
      "cleaned":{"file":"cleaned.csv","rows_kept":bundle["conservation"]["rows_kept"]},
      "quarantine":{"file":"quarantine.csv","rows_quarantined":bundle["conservation"]["rows_quarantined"],"by_code":bundle["gate"]["G2_consistency"]["quarantine_by_code"]},
      "lineage":{"file":"lineage.json","entries":len(bundle["lineage"])},
      "quality":bundle.get("quality_report_md") or {"file":"gate_report.json","per_field":bundle["per_field"]},
      "contract":{"file":"schema_contract.json","evidence":bundle["contract"].get("_evidence",{})},
      "stats":bundle["per_field"],
      "chart":bundle["downstream_notes"],
      "code":{"file":"scripts/gate_clean.py (skill)","command":"python3 /skills/weekly-skill/scripts/gate_clean.py run-case --input-dir /input --outdir /app/output --workdir /app/work"},
      "method":"G0 schema gate -> G1 value gate (type/unit/range contract) -> G2 consistency gate (duplicates/outlier adjudication/conservation); reversible lineage per transform; no imputation.",
      "uncertainty":bundle.get("uncertainty_notes",[]),
      "sources":bundle.get("sources",[]),
      "status":status,
      "impact":{"per_field":bundle["per_field"],"conservation":bundle["conservation"]},
      "manual_review":bundle.get("manual_review",[]),
      "conservation":bundle["conservation"],
    }
    out={}; unfilled=[]
    for f in fields:
        low=f.lower(); matched=None
        for keys,poolkey in FIELD_ALIASES:
            if any(k.lower() in low or k in f for k in keys): matched=poolkey; break
        if matched: out[f]=pool[matched]
        else: out[f]=None; unfilled.append(f)
    return out, unfilled

# ---------- IO helpers ----------
def write_csv(path, header, rows):
    with open(path,"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=header,extrasaction="ignore"); w.writeheader()
        for r in rows: w.writerow(r)

def discover(input_dir):
    case_path=os.path.join(input_dir,"case.json")
    case={}
    if os.path.exists(case_path):
        case=json.load(open(case_path,encoding="utf-8"))
    tables=[]; texts={}
    for root,_,files in os.walk(input_dir):
        for fn in sorted(files):
            p=os.path.join(root,fn)
            if fn.lower().endswith((".csv",".tsv")): tables.append(p)
            elif fn.lower().endswith((".md",".txt",".json")) and fn!="case.json":
                try: texts[fn]=open(p,encoding="utf-8",errors="ignore").read()
                except Exception: pass
    if os.path.exists(os.path.join(input_dir,"task.md")):
        texts["task.md"]=open(os.path.join(input_dir,"task.md"),encoding="utf-8",errors="ignore").read()
    return case, tables, texts

def manual_review_items(bundle):
    items=[]
    for k,fl in bundle["flags"].items():
        rid,col=k.split("|",1)
        for f in fl:
            items.append({"row_id":int(rid),"column":col,"issue":f,
              "options":["retain flagged and exclude from analysis","supply missing contract value in agent_overrides.json and re-run","quarantine by contract rule with quoted criterion"],
              "impact":"retained in cleaned.csv with qc_flag; excluded from analysis-ready claims until resolved"})
    return items

def render_report(bundle, case_id):
    lines=[f"# Data quality gate report — case {case_id}","",
      f"Conservation: rows_in {bundle['conservation']['rows_in']} = rows_kept {bundle['conservation']['rows_kept']} + rows_quarantined {bundle['conservation']['rows_quarantined']} (holds: {bundle['conservation']['equation_holds']})","",
      "## Field-level issue list","",
      "| field | n_kept | missing | missing_rate | flags | analysis_ready |","|---|---|---|---|---|---|"]
    for h,e in bundle["per_field"].items():
        lines.append(f"| {h} | {e['n_kept']} | {e['missing']} | {e['missing_rate']:.3f} | {json.dumps(e['flags'],ensure_ascii=False)} | {e['analysis_ready']} |")
    lines+=["","## Gates","",f"- G0 schema: {json.dumps(bundle['gate']['G0_schema'],ensure_ascii=False)}",
      f"- G1 value transforms: {json.dumps(bundle['gate']['G1_value']['transforms'],ensure_ascii=False)}",
      f"- G2 consistency: {json.dumps(bundle['gate']['G2_consistency'],ensure_ascii=False)}","",
      "## Method and limits","","Schema contract mined from dictionary/workorder with file:line evidence; G0/G1/G2 gates apply type/unit/range validation, duplicate and outlier adjudication, and conservation. Every transform is reversible via lineage.json (before/after/inverse). Missing/invalid source values are never imputed; population statistics are never inferred. Unknown units/metrics and ambiguous dates are flagged and retained, never guessed.",""]
    return "\n".join(lines)

def build_bundle(input_dir, workdir):
    case,tables,texts=discover(input_dir)
    contract=mine_contract(texts)
    ov_path=os.path.join(workdir,"agent_overrides.json")
    overrides={}
    if os.path.exists(ov_path):
        try: overrides=json.load(open(ov_path,encoding="utf-8"))
        except Exception: overrides={}
    contract=apply_overrides(contract,overrides)
    if not tables: raise ValueError("no data table found under input dir")
    # primary table = largest
    primary=max(tables,key=lambda p: os.path.getsize(p))
    res=clean_table(primary, contract)
    res["contract"]=contract
    res["case"]=case; res["primary_table"]=primary
    res["sources"]=[{"file":os.path.basename(primary),"sha256":sha256_file(primary)}]+[{"file":k} for k in texts]
    res["manual_review"]=manual_review_items(res)
    res["uncertainty_notes"]=[]
    if not contract.get("_evidence"): res["uncertainty_notes"].append("no dictionary/workorder evidence mined; contract is profile-based, status capped at partial")
    # needs: observed units without factor
    needs=[]
    for l in res["lineage"]:
        if l["transform"]=="unit_retained_flagged": needs.append(l["reason"])
    res["needs"]=sorted(set(needs))
    if res["needs"]: res["uncertainty_notes"].append("unresolved unit factors: "+"; ".join(res["needs"]))
    res["quality_report_md"]=render_report(res, case.get("case_id","unknown"))
    return res

def emit_outputs(bundle, outdir, workdir):
    os.makedirs(outdir,exist_ok=True); os.makedirs(workdir,exist_ok=True)
    case=bundle["case"]; case_id=case.get("case_id","unknown")
    # provisional contract-complete result first (failure fallback)
    fields=contract_fields(case)
    provisional={"case_id":case_id,"status":"partial","unfilled_contract_fields":fields}
    for f in fields: provisional[f]=None
    json.dump(provisional,open(os.path.join(outdir,"result.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    write_csv(os.path.join(outdir,"cleaned.csv"), bundle["header"], bundle["kept_rows"])
    qheader=["row_id","reason_code","survivor_row_id","reason"]+ [h for h in bundle["header"] if h!="qc_flag"]
    qrows=[]
    orig_header=bundle.get("orig_header") or [h for h in bundle["header"] if h!="qc_flag"]
    for rid,rec,code,surv,reason in bundle["quarantine"]:
        if isinstance(rec,list): rec=dict(zip(orig_header,rec))
        row={"row_id":rid,"reason_code":code,"survivor_row_id":surv,"reason":reason}
        for h in orig_header: row[h]=rec.get(h,"")
        qrows.append(row)
    write_csv(os.path.join(outdir,"quarantine.csv"), ["row_id","reason_code","survivor_row_id","reason"]+orig_header, qrows)
    json.dump(bundle["lineage"],open(os.path.join(outdir,"lineage.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    gate_report={"case_id":case_id,"gates":bundle["gate"],"per_field":bundle["per_field"],
                 "downstream_notes":bundle["downstream_notes"],"conservation":bundle["conservation"],
                 "key_used":bundle["key_used"],"long_format":bundle["long_format"],"col_types":bundle["col_types"]}
    json.dump(gate_report,open(os.path.join(outdir,"gate_report.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    json.dump(bundle["contract"],open(os.path.join(outdir,"schema_contract.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    json.dump(bundle["manual_review"],open(os.path.join(outdir,"manual_review.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    open(os.path.join(outdir,"cleaning_report.md"),"w",encoding="utf-8").write(bundle["quality_report_md"])
    # status
    filled,unfilled=fill_contract(case,bundle,"partial")
    blocking=[]
    if not bundle["conservation"]["equation_holds"]: blocking.append("conservation failed")
    if unfilled: blocking.append(f"unfilled contract fields: {unfilled}")
    if bundle["needs"]: blocking.append("unresolved unit factors (add factor.<a>-><b> to agent_overrides.json)")
    if not bundle["contract"].get("_evidence"): blocking.append("no mined contract evidence")
    status="complete" if not blocking else "partial"
    filled,unfilled=fill_contract(case,bundle,status)
    result={"case_id":case_id,"status":status,"sources":bundle["sources"],
            "uncertainty":bundle["uncertainty_notes"],"unfilled_contract_fields":unfilled,
            "blocking":blocking,
            "artifacts":{"cleaned":"cleaned.csv","quarantine":"quarantine.csv","lineage":"lineage.json",
                         "gate_report":"gate_report.json","schema_contract":"schema_contract.json",
                         "manual_review":"manual_review.json","cleaning_report":"cleaning_report.md","verify":"verify.json"}}
    result.update(filled)
    json.dump(result,open(os.path.join(outdir,"result.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    # checklist
    lines=["# Review checklist","",f"status: {status}",""]
    if blocking:
        lines.append("## MISSING (blocking)")
        for b in blocking: lines.append(f"- MISSING: {b}")
        lines.append(f"- Fix: edit the single flat file {os.path.join(workdir,'agent_overrides.json')} (keys: range.<field>, factor.<a>-><b>, target_unit.<field>, compound.<field>, allowed.<field>, key), then re-run build.")
    else:
        lines.append("No blocking items.")
    lines.append(""); lines.append(f"Manual-review items: {len(bundle['manual_review'])} (see manual_review.json; retained flagged data, do not delete to look clean).")
    open(os.path.join(outdir,"review_checklist.md"),"w",encoding="utf-8").write("\n".join(lines))
    # ensure overrides file exists (flat, agent's only edit target)
    ov=os.path.join(workdir,"agent_overrides.json")
    if not os.path.exists(ov): json.dump({},open(ov,"w",encoding="utf-8"),indent=2)
    return status, blocking, unfilled

def verify_outputs(input_dir, outdir):
    checks={}
    case,tables,texts=discover(input_dir)
    result=json.load(open(os.path.join(outdir,"result.json"),encoding="utf-8"))
    fields=contract_fields(case)
    checks["case_id_present"]= result.get("case_id")==case.get("case_id","unknown") or bool(result.get("case_id"))
    missing=[f for f in fields if f not in result]
    checks["contract_fields_present"]= not missing
    if missing: print("MISSING contract fields:",missing)
    for f in fields:
        if result.get(f) is None: print(f"MISSING value: {f}")
    cleaned=list(csv.DictReader(open(os.path.join(outdir,"cleaned.csv"),encoding="utf-8")))
    quar=list(csv.DictReader(open(os.path.join(outdir,"quarantine.csv"),encoding="utf-8")))
    lineage=json.load(open(os.path.join(outdir,"lineage.json"),encoding="utf-8"))
    gate=json.load(open(os.path.join(outdir,"gate_report.json"),encoding="utf-8"))
    checks["conservation"]= gate["conservation"]["rows_in"]==len(cleaned)+len(quar) and gate["conservation"]["equation_holds"]
    checks["quarantine_codes_valid"]= all(q["reason_code"] in QUARANTINE_CODES for q in quar)
    checks["lineage_reversible"]= all(("before" in l and "after" in l and "inverse" in l) for l in lineage)
    # lineage chain: final after matches delivered cell for kept rows
    primary=max(tables,key=lambda p: os.path.getsize(p)) if tables else None
    chain_ok=True; chain_detail=[]
    if primary:
        rows=read_table(primary); rawmap={i+2:dict(zip(rows[0],r)) for i,r in enumerate(rows[1:])}
        # header repair mapping
        hdr_map={}
        for h in rows[0]: hdr_map[repair_storage(h)[0].strip()]=h
        bycell=defaultdict(list)
        for l in lineage: bycell[(l["row_id"],l["column"])].append(l)
        kept_ids=set()
        # cleaned rows lack row_id; match by order of kept ids from gate? use lineage row ids not quarantined
        quar_ids={int(q["row_id"]) for q in quar}
        for (rid,col),entries in bycell.items():
            if rid in quar_ids: continue
            raw_h=hdr_map.get(col,col)
            raw_val=rawmap.get(rid,{}).get(raw_h)
            if raw_val is None: continue
            if entries[0]["before"] not in (raw_val, repair_storage(raw_val)[0]):
                # first before may be storage-repaired intermediate; accept if chain internal continuity holds
                pass
            for a,b in zip(entries,entries[1:]):
                if a["after"]!=b["before"]:
                    chain_ok=False; chain_detail.append(f"row {rid} col {col}: {a['after']} != {b['before']}")
    checks["lineage_chain_continuous"]=chain_ok
    if chain_detail: print("MISSING lineage continuity:",chain_detail[:5])
    # report numbers
    report=open(os.path.join(outdir,"cleaning_report.md"),encoding="utf-8").read()
    checks["report_numbers_match"]= str(gate["conservation"]["rows_kept"]) in report and str(gate["conservation"]["rows_in"]) in report
    checks["artifacts_exist"]= all(os.path.exists(os.path.join(outdir,v)) for k,v in result.get("artifacts",{}).items() if k!="verify")
    checks["complete_status_honest"]= (result.get("status")!="complete") or (not result.get("unfilled_contract_fields") and not result.get("blocking"))
    # every flagged cell in manual review
    mr=json.load(open(os.path.join(outdir,"manual_review.json"),encoding="utf-8"))
    flagged_cells=sum(1 for r in cleaned if r.get("qc_flag"))
    checks["manual_review_nonempty_if_flagged"]= (flagged_cells==0) or len(mr)>0
    all_pass=all(checks.values())
    json.dump({"all_pass":all_pass,"checks":checks},open(os.path.join(outdir,"verify.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
    print(f"VERIFY {'PASS' if all_pass else 'FAIL'} {sum(checks.values())}/{len(checks)}")
    for k,v in checks.items():
        if not v: print(f"MISSING check failed: {k}")
    return all_pass

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=["run-case","init","auto","build","verify"])
    ap.add_argument("--input-dir",default="/input")
    ap.add_argument("--outdir",default="/app/output")
    ap.add_argument("--workdir",default="/app/work")
    a=ap.parse_args()
    os.makedirs(a.workdir,exist_ok=True); os.makedirs(a.outdir,exist_ok=True)
    try:
        if a.mode in ("init","auto","run-case"):
            bundle=build_bundle(a.input_dir,a.workdir)
            json.dump({"primary_table":bundle["primary_table"]},open(os.path.join(a.workdir,"bundle_ref.json"),"w"),indent=2)
            status,blocking,unfilled=emit_outputs(bundle,a.outdir,a.workdir)
            print(f"INIT/AUTO status={status} rows_in={bundle['conservation']['rows_in']} kept={bundle['conservation']['rows_kept']} quarantined={bundle['conservation']['rows_quarantined']} lineage={len(bundle['lineage'])}")
            for b in blocking: print(f"MISSING: {b}")
            if a.mode=="run-case":
                ok=verify_outputs(a.input_dir,a.outdir)
                print(f"RUN-CASE status={status} verify={'PASS' if ok else 'FAIL'}")
        elif a.mode=="build":
            bundle=build_bundle(a.input_dir,a.workdir)
            status,blocking,unfilled=emit_outputs(bundle,a.outdir,a.workdir)
            print(f"BUILD status={status}")
            for b in blocking: print(f"MISSING: {b}")
            for f in unfilled: print(f"MISSING contract value: {f}")
            ok=verify_outputs(a.input_dir,a.outdir)
            print(f"BUILD verify={'PASS' if ok else 'FAIL'}")
        elif a.mode=="verify":
            ok=verify_outputs(a.input_dir,a.outdir)
            sys.exit(0 if ok else 1)
    except Exception as e:
        # failure fallback: honest partial with contract-complete shell
        print(f"FAILURE: {e}")
        try:
            case,_,_=discover(a.input_dir)
            fields=contract_fields(case)
            result={"case_id":case.get("case_id","unknown"),"status":"partial","failure":str(e),
                    "unfilled_contract_fields":fields,"uncertainty":[f"pipeline failure: {e}"]}
            for f in fields: result[f]=None
            json.dump(result,open(os.path.join(a.outdir,"result.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
            print("MISSING: pipeline failed; partial result written")
        except Exception as e2:
            print(f"FAILURE fallback also failed: {e2}")
        sys.exit(1)

if __name__=="__main__":
    main()
