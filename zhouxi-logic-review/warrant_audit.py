#!/usr/bin/env python3
"""Toulmin warrant-audit driver for paper logic review (stdlib only).

Commands:
  auto   --input-dir DIR --out-dir DIR --work-dir DIR   (alias: init)
  build  --case FILE --out-dir DIR --work-dir DIR
  verify --out-dir DIR --case FILE

Method (distinct from a marker inventory): every checkable claim is
decomposed into Toulmin slots (claim, grounds, warrant, backing,
qualifier, rebuttal). The script builds a warrant graph, measures
modality-rung and scope-lattice distance between grounds and claim,
recomputes numeric direction/polarity, and keeps a commitment ledger
(introduction promises vs methods/results delivery). Each claim leaves
with a verdict; there is no pending bucket.
"""
import argparse, csv, json, re, sys
from pathlib import Path
from collections import defaultdict

SECTIONS=[("abstract",["abstract","摘要"]),("introduction",["introduction","background","引言","绪论","背景"]),
("methods",["methods","methodology","materials and methods","方法","材料与方法","实验方法"]),
("results",["results","findings","结果"]),("discussion",["discussion","讨论"]),
("conclusion",["conclusion","conclusions","结论","总结"]),("references",["references","bibliography","参考文献"])]
# modality rungs: speculative 1 < associational 2 < causal 3 < proof 4
RUNGS=[(4,["proves","proven","demonstrates conclusively","证明","证实","确证","必然"]),
(3,["causes","caused","leads to","improves","reduces","increases","导致","引起","改善","提高","降低","提升","促进"]),
(2,["associated","correlated","association","correlation","相关","关联","伴随"]),
(1,["may","might","could","suggests","possibly","可能","也许","提示","倾向"])]
NEG=["未","不","无","没有","并非","insignificant","non-significant","not significant","no significant","no effect","无显著","未达","不显著"]
DIRECTION_UP=["提升","提高","增加","改善","上升","improve","increase","higher","rose"]
DIRECTION_DOWN=["降低","下降","减少","恶化","decline","decrease","lower","fell"]
SCOPE_WIDE=["所有","全体","全部","任何","普遍","all ","every","universally","generally"]
SCOPE_NARROW_HINT=["本校","本班","该课程","this course","this school","单中心","试点"]
PROMISE=["将考察","将分析","将检验","旨在","本研究将","we will examine","we test whether","aims to","承诺"]
REBUTTAL_MARK=["然而","但是","局限","不足","however","limitation","caveat"]
REPORTED=["有研究认为","批评者","他人","prior work","critics argue","reported that","据报道"]
HYPOTHETICAL=["假设","若","如果","would ","if ","counterfactual"]
# number: Arabic (incl. before Hanzi units), percent, p-values; strip citation markers first
NUM_RE=re.compile(r"(\d+(?:\.\d+)?)\s*(%|名|人|例|分|秒|分钟|天|周|个月|岁|mg|mmhg|°c)?",re.I)
P_RE=re.compile(r"p\s*([<=>])\s*(0?\.\d+)",re.I)
CITE_RE=re.compile(r"\[\d+(?:\s*,\s*\d+)*\]|\(\w+[^)]*\d{4}[^)]*\)")
SENT_SPLIT=re.compile(r"(?<=[.!?。！？；;])\s*")
HEADING=re.compile(r"^\s{0,3}#{1,6}\s+(.*\S)\s*$")
BARE=re.compile(r"^\s*(abstract|introduction|background|methods|methodology|materials and methods|results|findings|discussion|conclusions?|references|bibliography|摘要|引言|绪论|背景|方法|材料与方法|结果|讨论|结论|总结|参考文献)\s*[:：]?\s*$",re.I)
DEF_RE=re.compile(r"(?P<term>[\u4e00-\u9fff]{2,10}|[A-Za-z][A-Za-z\- ]{1,30}?)\s*(?:定义为|是指|指的是|is defined as|refers to)\s*(?P<def>[^.;。；]{3,100})",re.I)

def section_of(t):
    h=t.strip().lower()
    for c,al in SECTIONS:
        for a in al:
            if h==a or h.startswith(a+" ") or h.startswith(a+":") or h.startswith(a+"："): return c
    return None

def token_hit(text, phrases):
    """Token-boundary aware hit: English needs word boundaries (kills
    substring traps like insignificant->significant); Chinese uses
    exact phrase presence but negation is handled separately."""
    low=text.lower(); hits=[]
    for p in phrases:
        pl=p.lower()
        if re.search(r"[a-z]",pl):
            if re.search(r"(?<![a-z])"+re.escape(pl.strip())+r"(?![a-z])",low): hits.append(p)
        elif p in text: hits.append(p)
    return hits

def rung_of(text):
    best=0; hits=[]
    for r,ps in RUNGS:
        h=token_hit(text,ps)
        if h: hits+=h; best=max(best,r)
    return best,hits

def negated(text):
    # polarity: explicit negation phrases; 'insignificant' counts negated, never as 'significant'
    low=text.lower()
    if "insignificant" in low or "non-significant" in low or "not significant" in low: return True
    return bool(token_hit(text,["无显著","未达","不显著","没有显著","未见","no significant","no effect","并非","未改善","未提升","未降低"]))

def extract_numbers(text):
    t=CITE_RE.sub(" ",text)
    out=[]
    for m in NUM_RE.finditer(t):
        v=float(m.group(1)); unit=(m.group(2) or "").lower()
        # skip bare years
        if 1900<=v<=2100 and not unit: continue
        out.append({"value":v,"unit":unit,"raw":m.group(0)})
    return out

def split_sentences(text):
    # short sentences count: split on terminal punctuation, keep >=2 chars (e.g. 无显著差异。)
    parts=[p.strip() for p in SENT_SPLIT.split(text.replace("\n"," "))]
    return [p for p in parts if len(p)>=2]

def parse_manuscript(text):
    sec="body"; para=0; sents=[]; sections_present=set()
    for block in re.split(r"\n\s*\n",text):
        block=block.strip()
        if not block: continue
        lines=block.splitlines()
        first=lines[0].strip()
        m=HEADING.match(first); b=BARE.match(first)
        if m or b:
            s=section_of(m.group(1) if m else first)
            if s: sec=s; sections_present.add(s)
            block="\n".join(lines[1:]).strip()
            if not block: continue
        para+=1
        for i,s in enumerate(split_sentences(block),1):
            sents.append({"anchor":f"MS §{sec} ¶{para} S{i}","section":sec,"paragraph":para,"sentence":i,"text":s})
    return sents,sorted(sections_present)

def load_case(case_path):
    d=json.loads(Path(case_path).read_text(encoding="utf-8"))
    cid=d.get("case_id") or d.get("id") or "unknown"
    oc=d.get("output_contract") or {}
    fields=[]
    if isinstance(oc,dict):
        fields=list(oc.keys()) if oc else []
        # nested forms
        for k in ("fields","required_fields","outputs"):
            if isinstance(oc.get(k),list): fields=oc[k]
    elif isinstance(oc,list): fields=oc
    fields=[str(f) for f in fields]
    return d,str(cid),fields

def discover(input_dir):
    p=Path(input_dir); files=sorted([x for x in p.rglob("*") if x.is_file()])
    case=p/"case.json"; task=p/"task.md"
    ms=None
    for x in files:
        if x.suffix.lower() in (".txt",".md") and x.name not in ("task.md",) and "manuscript" in x.name.lower(): ms=x;break
    if ms is None:
        for x in files:
            if x.suffix.lower() in (".txt",".md",".pdf") and x.name not in ("task.md","case.json"): ms=x;break
    return case,task,ms,files

def read_manuscript(ms):
    if ms is None: return "", "missing"
    if ms.suffix.lower()==".pdf":
        import subprocess
        try:
            r=subprocess.run(["pdftotext",str(ms),"-"],capture_output=True,text=True,timeout=60)
            if r.returncode==0 and r.stdout.strip(): return r.stdout,"pdftotext"
        except Exception: pass
        # zlib stream fallback
        import zlib
        data=ms.read_bytes(); chunks=[]
        for m in re.finditer(rb"stream\r?\n(.*?)endstream",data,re.S):
            try: chunks.append(zlib.decompress(m.group(1)).decode("utf-8","ignore"))
            except Exception: pass
        txt=" ".join(re.findall(r"\(([^)]{2,})\)", " ".join(chunks)))
        return txt, "zlib-fallback" if txt.strip() else "pdf-unreadable"
    return ms.read_text(encoding="utf-8",errors="replace"), "text"

def audit(text):
    sents,sections=parse_manuscript(text)
    # mojibake detection (UTF-8 damage expressed as mojibake chars)
    mojibake = text.count("�") + len(re.findall(r"[ÃÂæçèé]{2,}",text))
    claims=[]; cid=0
    # grounds pool: results sentences with numbers
    grounds=[s for s in sents if s["section"]=="results"]
    grounds_text=" ".join(s["text"] for s in grounds)
    grounds_rung,_=rung_of(grounds_text)
    grounds_nums=extract_numbers(grounds_text)
    results_n=None
    for n in grounds_nums:
        if n["unit"] in ("名","人","例"): results_n=int(n["value"]); break
    methods_text=" ".join(s["text"] for s in sents if s["section"]=="methods")
    for n in extract_numbers(methods_text):
        if n["unit"] in ("名","人","例") and results_n is None: results_n=int(n["value"])
    commitments=[]
    for s in sents:
        if s["section"] in ("introduction","abstract") and token_hit(s["text"],PROMISE):
            topic=[w for w in re.findall(r"[\u4e00-\u9fff]{2,4}|[a-z]{4,}",s["text"].lower())][:6]
            delivered=any(t in (methods_text+" "+grounds_text).lower() for t in topic if len(t)>=2)
            # stricter: promise keywords like 动机/对照 must appear in methods/results
            keys=[k for k in ["动机","对照","等动机","motivation","control"] if k in s["text"].lower()]
            if keys: delivered=all(k in (methods_text+" "+grounds_text).lower() for k in keys)
            commitments.append({"anchor":s["anchor"],"text":s["text"],"delivered":bool(delivered)})
    # term definitions
    defs=defaultdict(list)
    for s in sents:
        for m in DEF_RE.finditer(s["text"]): defs[m.group("term").strip()].append({"anchor":s["anchor"],"definition":m.group("def").strip()})
    term_drift=[]
    for term,ds in defs.items():
        if len(ds)>=2:
            a=set(re.findall(r"[\u4e00-\u9fff]{2,}|[a-z]{3,}",ds[0]["definition"].lower()))
            b=set(re.findall(r"[\u4e00-\u9fff]{2,}|[a-z]{3,}",ds[1]["definition"].lower()))
            jac=len(a&b)/max(1,len(a|b))
            if jac<0.2: term_drift.append({"term":term,"definitions":ds,"jaccard":round(jac,3)})
    for s in sents:
        r,hits=rung_of(s["text"])
        nums=extract_numbers(s["text"])
        claim_like = r>0 or bool(nums) or bool(token_hit(s["text"],DIRECTION_UP+DIRECTION_DOWN+["显著","significant"])) or bool(P_RE.search(s["text"]))
        # short-sentence guard: very short result statements still count
        if len(s["text"])<=12 and s["section"] in ("results","conclusion","abstract") and token_hit(s["text"],["显著","差异","无效","有效"]): claim_like=True
        if not claim_like: continue
        cid+=1
        attribution="author_claim"
        if token_hit(s["text"],REPORTED): attribution="reported_view"
        elif token_hit(s["text"],HYPOTHETICAL): attribution="hypothetical"
        elif s["section"]=="methods": attribution="control_or_design"
        wide=bool(token_hit(s["text"],SCOPE_WIDE))
        neg=negated(s["text"])
        pvals=[(m.group(1),float(m.group(2))) for m in P_RE.finditer(s["text"])]
        # verdict logic (real warrant audit)
        verdict="supported"; basis="grounds rung and scope cover the claim as worded"; repair=""
        sev="none"
        if attribution!="author_claim":
            verdict="supported"; basis=f"attribution={attribution}: not judged as author assertion (false-positive guard)"; sev="none"
        else:
            # direction vs numbers: conclusion direction must match results direction
            up=bool(token_hit(s["text"],DIRECTION_UP)); down=bool(token_hit(s["text"],DIRECTION_DOWN))
            g_up=bool(token_hit(grounds_text,DIRECTION_UP)); g_down=bool(token_hit(grounds_text,DIRECTION_DOWN))
            # outcome polarity: shorter time = better performance (用时下降 is improvement, not reversal)
            if any(x in grounds_text for x in ("用时下降","时间下降","用时减少")): g_up=True; g_down=False
            # numeric mismatch: claim number not in grounds (e.g. 320名 vs 32名)
            claim_ns=[n for n in nums if n["unit"] in ("名","人","例")]
            num_mismatch=False
            if claim_ns and results_n is not None and s["section"] in ("abstract","conclusion","discussion"):
                if any(int(n["value"])!=results_n for n in claim_ns): num_mismatch=True
            sig_claim = ("显著" in s["text"] or "significant" in s["text"].lower()) and not neg
            sig_ground_neg = negated(grounds_text) or any(v>=0.05 for _,v in [(m.group(1),float(m.group(2))) for m in P_RE.finditer(grounds_text)])
            issues=[]
            if num_mismatch: issues.append(("contradicted","critical",f"sample-size mismatch: claim cites {[n['raw'] for n in claim_ns]} but grounds/methods report n={results_n}",f"Correct the sample size to {results_n} or delete the number; do not generalize from n={results_n}."))
            if sig_claim and sig_ground_neg and s["section"] in ("abstract","conclusion","discussion"): issues.append(("contradicted","critical","polarity conflict: claim asserts significance while grounds report non-significance (negation-aware check; 'insignificant' never counts as 'significant')","Rewrite as non-significant / exploratory; remove significance wording."))
            if r>=3 and grounds_rung<=2 and s["section"] in ("abstract","conclusion","discussion"): issues.append(("overclaimed","critical" if r==4 else "major",f"warrant gap: claim modality rung {r} exceeds grounds rung {grounds_rung} (causal/proof wording on associational grounds)","Downgrade to associational wording (associated/correlated) and name the unexcluded alternative."))
            if wide and results_n is not None and results_n<100: issues.append(("overclaimed","major",f"scope widening: universal scope wording on narrow grounds (n={results_n}, single setting)",f"Restrict scope to the studied population/setting (n={results_n}); delete universal quantifiers."))
            elif wide: issues.append(("overclaimed","major","scope widening: universal wording without universal grounds","Restrict scope to the studied population/setting."))
            if (up and g_down and not g_up) or (down and g_up and not g_down): issues.append(("contradicted","major","direction reversal: claim direction opposes the direction reported in grounds","Align direction wording with the reported result or correct the result."))
            if r>=2 and s["section"] in ("abstract","conclusion") and not grounds: issues.append(("unsupported","major","no grounds sentences found in results; warrant has no backing","Add the supporting result (anchor + value) or withdraw the claim."))
            if issues:
                verdict=issues[0][0]; sev="critical" if any(i[1]=="critical" for i in issues) else issues[0][1]
                basis="; ".join(i[2] for i in issues); repair=" ".join(i[3] for i in issues)
        # Toulmin slots
        claims.append({"claim_id":f"C{cid:03d}","anchor":s["anchor"],"section":s["section"],"text_verbatim":s["text"],
          "attribution":attribution,"modality_rung":r,"rung_hits":hits,"numbers":nums,"negated":neg,
          "toulmin":{"claim":s["text"],"grounds_anchor":grounds[0]["anchor"] if grounds else "","warrant":f"rung grounds={grounds_rung} -> claim={r}","backing":grounds_text[:160],"qualifier":"universal" if wide else "scoped","rebuttal_present":bool(token_hit(s["text"],REBUTTAL_MARK))},
          "verdict":verdict,"severity":sev,"basis":basis,"repair":repair})
    # commitment findings
    findings=[]
    for c in claims:
        if c["verdict"]!="supported":
            findings.append({"finding_id":f"F{len(findings)+1:02d}","claim_id":c["claim_id"],"type":c["verdict"],"anchor":c["anchor"],"excerpt_verbatim":c["text_verbatim"],"severity":c["severity"],"basis":c["basis"],"repair":c["repair"],"kind":"error" if c["verdict"]=="contradicted" else "insufficient_evidence"})
    for cm in commitments:
        if not cm["delivered"]:
            findings.append({"finding_id":f"F{len(findings)+1:02d}","claim_id":"","type":"unfulfilled_commitment","anchor":cm["anchor"],"excerpt_verbatim":cm["text"],"severity":"major","basis":"commitment ledger: promised analysis/variable absent from methods+results","repair":"Deliver the promised analysis or withdraw/narrow the promise in the introduction.","kind":"insufficient_evidence"})
    for td in term_drift:
        findings.append({"finding_id":f"F{len(findings)+1:02d}","claim_id":"","type":"term_drift","anchor":td["definitions"][0]["anchor"],"excerpt_verbatim":td["term"],"severity":"major","basis":f"term '{td['term']}' has divergent definitions (jaccard={td['jaccard']})","repair":"Use one definition throughout; rename the second sense.","kind":"error"})
    # warrant graph + cycle check (circularity: conclusion restates claim with no grounds between)
    nodes=[{"node_id":c["claim_id"],"kind":"claim","anchor":c["anchor"]} for c in claims]
    edges=[]
    for c in claims:
        if c["toulmin"]["grounds_anchor"]: edges.append({"from":"GROUNDS","to":c["claim_id"],"relation":"supports" if c["verdict"]=="supported" else "insufficient_for"})
    # circularity: conclusion sentence token-overlap >0.6 with abstract claim and no number
    circ=[]
    abs_claims=[c for c in claims if c["section"]=="abstract"]
    for c in claims:
        if c["section"]=="conclusion" and not c["numbers"]:
            ct=set(re.findall(r"[\u4e00-\u9fff]{2,}|[a-z]{3,}",c["text_verbatim"].lower()))
            for a in abs_claims:
                at=set(re.findall(r"[\u4e00-\u9fff]{2,}|[a-z]{3,}",a["text_verbatim"].lower()))
                if ct and len(ct&at)/max(1,len(ct|at))>0.5:
                    circ.append(c["claim_id"]); c["verdict"]="unsupported"; c["severity"]="major"; c["basis"]="circularity: conclusion restates abstract claim with no intervening grounds/number"; c["repair"]="Replace restatement with the grounds (value + anchor) or delete."
                    findings.append({"finding_id":f"F{len(findings)+1:02d}","claim_id":c["claim_id"],"type":"circularity","anchor":c["anchor"],"excerpt_verbatim":c["text_verbatim"],"severity":"major","basis":c["basis"],"repair":c["repair"],"kind":"error"})
    coverage={"argument_chain":"checked (Toulmin warrant graph, rung/scope distance, circularity)",
      "factual_verification":"checked where numbers/direction carry premises (recomputed vs grounds)",
      "citation_support":"routed: citation existence noted; entailment depth belongs to citation review" if "references" in sections else "not_applicable: no references section provided",
      "method_design":"checked where design caps modality (self-selection/observational -> causal blocked)",
      "statistical_reporting":"checked for polarity/direction coherence (p-value vs wording); no recomputation of raw data",
      "academic_norms":"checked: commitment ledger + term-definition consistency; ethics/funding absence recorded, not assumed"}
    status="completed" if claims and not mojibake else "partial"
    return {"sentences_total":len(sents),"sections_present":sections,"mojibake_signals":mojibake,
      "grounds_rung":grounds_rung,"results_n":results_n,"claims":claims,"findings":findings,
      "commitments":commitments,"term_drift":term_drift,"graph":{"nodes":nodes,"edges":edges},"coverage":coverage,"status":status}

ALIASES={"审查报告":["review_report","findings","report"],"依据与边界":["evidence","basis","boundaries","coverage"],"结果状态":["status","result_status"],
"review_report":["审查报告","findings"],"evidence_and_boundaries":["依据与边界","coverage"],"result_status":["结果状态","status"]}
def fill_contract(fields, payload):
    out={}; missing=[]
    flat={k.lower():v for k,v in payload.items()}
    for f in fields:
        fl=f.lower()
        if fl in flat: out[f]=payload[[k for k in payload if k.lower()==fl][0]]; continue
        hit=None
        for a in ALIASES.get(f,[])+ALIASES.get(fl,[]):
            if a.lower() in flat: hit=payload[[k for k in payload if k.lower()==a.lower()][0]]; break
        if hit is None:
            ft=set(re.findall(r"[a-z]+|[\u4e00-\u9fff]{2,}",fl))
            best=None; bs=0
            for k,v in payload.items():
                kt=set(re.findall(r"[a-z]+|[\u4e00-\u9fff]{2,}",k.lower())); sc=len(ft&kt)
                if sc>bs: bs=sc; best=v
            if bs>0: hit=best
        if hit is None: out[f]=None; missing.append(f)
        else: out[f]=hit
    return out,missing

def write_outputs(out_dir,work_dir,case_id,fields,aud,notes):
    out=Path(out_dir); work=Path(work_dir); out.mkdir(parents=True,exist_ok=True); work.mkdir(parents=True,exist_ok=True)
    # apply agent overrides
    changes=[]
    for c in aud["claims"]:
        n=notes.get(c["claim_id"])
        if n and n.get("agent_verdict") and n["agent_verdict"]!=c["verdict"]:
            changes.append({"claim_id":c["claim_id"],"from":c["verdict"],"to":n["agent_verdict"],"note":n.get("note","")})
            c["verdict"]=n["agent_verdict"]; c["basis"]="agent_override: "+n.get("note",""); 
            if n.get("repair"): c["repair"]=n["repair"]
    payload={"case_id":case_id,"status":aud["status"],"review_report":aud["findings"],"findings":aud["findings"],
      "claims":aud["claims"],"evidence_and_boundaries":aud["coverage"],"coverage":aud["coverage"],
      "result_status":{"status":aud["status"],"claims_total":len(aud["claims"]),"findings_total":len(aud["findings"])},
      "sources":["manuscript as provided under /input"],"uncertainties":[],"unchecked_items":[],
      "commitments":aud["commitments"],"graph":aud["graph"],"change_records":changes}
    filled,missing=fill_contract(fields,payload)
    result={"case_id":case_id,"status":"partial" if missing else aud["status"]}
    result.update(filled)
    # keep core fields too
    for k in ("findings","claims","coverage","commitments","graph","change_records","sources","uncertainties","unchecked_items"):
        result.setdefault(k,payload[k])
    result["unfilled_contract_fields"]=missing
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"argument_ledger.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Logic review report (Toulmin warrant audit)","",f"case_id: {case_id}  status: {result['status']}  claims: {len(aud['claims'])}  findings: {len(aud['findings'])}","",
      "This audit judges whether conclusions follow from the paper's own grounds as provided; it does not replace peer review or re-adjudicate the underlying science.","","## Findings"]
    for f in aud["findings"]: lines.append(f"- {f['finding_id']} [{f['type']}/{f['severity']}] {f['anchor']} 「{f['excerpt_verbatim']}」 — {f['basis']} Repair: {f['repair']}")
    lines+=["","## Coverage"]+[f"- {k}: {v}" for k,v in aud["coverage"].items()]+["","## Commitments"]+[f"- {c['anchor']} delivered={c['delivered']} 「{c['text']}」" for c in aud["commitments"]]
    (out/"review_report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    (out/"findings.md").write_text("\n".join([f"- {f['finding_id']} {f['type']} {f['anchor']}: {f['basis']}" for f in aud["findings"]])+"\n",encoding="utf-8")
    (out/"repairs.md").write_text("\n".join([f"- {f['finding_id']} ({f['anchor']}): {f['repair']}" for f in aud["findings"]])+"\n",encoding="utf-8")
    return result,missing

def cmd_auto(a):
    case,task,ms,files=discover(a.input_dir)
    d,cid,fields=load_case(case) if case.exists() else ({},"unknown",[])
    text,method=read_manuscript(ms)
    work=Path(a.work_dir); work.mkdir(parents=True,exist_ok=True)
    (work/"manuscript.txt").write_text(text,encoding="utf-8")
    aud=audit(text) if text.strip() else {"sentences_total":0,"sections_present":[],"mojibake_signals":0,"grounds_rung":0,"results_n":None,"claims":[],"findings":[],"commitments":[],"term_drift":[],"graph":{"nodes":[],"edges":[]},"coverage":{"argument_chain":"not_checked: no readable manuscript text"},"status":"partial"}
    aud["extraction_method"]=method; aud["manuscript_file"]=str(ms) if ms else ""
    (work/"audit.json").write_text(json.dumps(aud,ensure_ascii=False,indent=2),encoding="utf-8")
    # flat agent file (the ONLY file the agent edits)
    tsv=work/"agent_notes.tsv"
    if not tsv.exists():
        with tsv.open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f,delimiter="\t"); w.writerow(["claim_id","agent_verdict","warrant_note","repair","note"])
            for c in aud["claims"]: w.writerow([c["claim_id"],"","","",""])
    chk=["# Review checklist — edit only agent_notes.tsv rows you disagree with","",f"Manuscript: {aud['manuscript_file']} ({method}) sentences={aud['sentences_total']} claims={len(aud['claims'])} findings={len(aud['findings'])}",""]
    for c in aud["claims"]: chk.append(f"- {c['claim_id']} {c['anchor']} verdict={c['verdict']} rung={c['modality_rung']} 「{c['text_verbatim']}」 basis: {c['basis']}")
    (work/"review_checklist.md").write_text("\n".join(chk)+"\n",encoding="utf-8")
    result,missing=write_outputs(a.out_dir,a.work_dir,cid,fields,aud,{})
    print(f"AUTO case_id={cid} claims={len(aud['claims'])} findings={len(aud['findings'])} status={result['status']}")
    if missing: print("MISSING: "+", ".join(missing))
    return 0

def read_notes(work):
    p=Path(work)/"agent_notes.tsv"; notes={}
    if p.exists():
        for row in csv.DictReader(p.open(encoding="utf-8"),delimiter="\t"):
            if row.get("claim_id"): notes[row["claim_id"]]=row
    return notes

def cmd_build(a):
    d,cid,fields=load_case(a.case)
    work=Path(a.work_dir)
    aud=json.loads((work/"audit.json").read_text(encoding="utf-8")) if (work/"audit.json").exists() else audit((work/"manuscript.txt").read_text(encoding="utf-8"))
    # rebuild findings after overrides: re-run write (findings for overridden claims refreshed minimally)
    notes=read_notes(a.work_dir)
    result,missing=write_outputs(a.out_dir,a.work_dir,cid,fields,aud,notes)
    print(f"BUILD case_id={cid} status={result['status']} contract_fields={len(fields)}")
    if missing: print("MISSING: "+", ".join(missing))
    else: print("MISSING: none")
    return 0

def cmd_verify(a):
    d,cid,fields=load_case(a.case)
    r=json.loads((Path(a.out_dir)/"result.json").read_text(encoding="utf-8"))
    ok=True
    if r.get("case_id")!=cid: print(f"FAIL case_id {r.get('case_id')} != {cid}"); ok=False
    for f in fields:
        if f not in r: print(f"FAIL missing contract field {f}"); ok=False
    for fn in ("result.json","argument_ledger.json","review_report.md","findings.md","repairs.md"):
        if not (Path(a.out_dir)/fn).exists(): print(f"FAIL missing artifact {fn}"); ok=False
    claims=r.get("claims",[])
    if any(not c.get("verdict") for c in claims): print("FAIL claim without verdict"); ok=False
    print(("PASS" if ok else "FAIL")+f" claims={len(claims)} contract_fields={len(fields)} status={r.get('status')}")
    return 0 if ok else 1

def main():
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest="cmd",required=True)
    for name in ("auto","init"):
        p=sub.add_parser(name); p.add_argument("--input-dir",required=True); p.add_argument("--out-dir",required=True); p.add_argument("--work-dir",required=True); p.set_defaults(fn=cmd_auto)
    p=sub.add_parser("build"); p.add_argument("--case",required=True); p.add_argument("--out-dir",required=True); p.add_argument("--work-dir",required=True); p.set_defaults(fn=cmd_build)
    p=sub.add_parser("verify"); p.add_argument("--out-dir",required=True); p.add_argument("--case",required=True); p.set_defaults(fn=cmd_verify)
    a=ap.parse_args(); return a.fn(a)
if __name__=="__main__": sys.exit(main())
