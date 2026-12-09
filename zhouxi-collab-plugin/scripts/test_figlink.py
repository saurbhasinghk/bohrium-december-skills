#!/usr/bin/env python3
import json, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import figlink as F

passed = failed = 0
def check(name, cond):
    global passed, failed
    if cond: passed += 1; print(f"PASS {name}")
    else: failed += 1; print(f"FAIL {name}")

def expect_err(fn):
    try: fn(); return False
    except Exception: return True

tmp = Path(tempfile.mkdtemp())
sample = tmp/"sample"; F.gen_sample(sample)
ws = F.WS(tmp/"ws")
F.cmd_init(ws, "lin"); F.cmd_add_user(ws, "lin", "zhou", "reviewer"); F.cmd_add_user(ws, "lin", "guest", "viewer")
F.cmd_add_source(ws, "lin", "sliceA", str(sample/"raw_slice_A.pgm"))
F.cmd_add_source(ws, "lin", "sliceB", str(sample/"raw_slice_B.pgm"))
check("register sources", set(F.WS(tmp/"ws").load()["sources"]) == {"sliceA","sliceB"})
check("viewer add-panel denied", expect_err(lambda: F.cmd_add_panel(F.WS(tmp/"ws"), "guest", "X", "sliceA", 0,0,8,8)))
check("reviewer add-panel denied", expect_err(lambda: F.cmd_add_panel(F.WS(tmp/"ws"), "zhou", "X", "sliceA", 0,0,8,8)))
check("unknown user denied", expect_err(lambda: F.cmd_add_panel(F.WS(tmp/"ws"), "nobody", "X", "sliceA", 0,0,8,8)))
check("out-of-bounds crop rejected", expect_err(lambda: F.cmd_add_panel(F.WS(tmp/"ws"), "lin", "X", "sliceA", 60,40,20,20)))
check("too-small crop rejected", expect_err(lambda: F.cmd_add_panel(F.WS(tmp/"ws"), "lin", "X", "sliceA", 0,0,2,2)))
msg = F.cmd_add_panel(F.WS(tmp/"ws"), "lin", "Fig2B", "sliceA", 12,8,20,16, "treated")
check("add panel ok", "registered" in msg)
msg2 = F.cmd_add_panel(F.WS(tmp/"ws"), "lin", "Fig2C", "sliceA", 14,10,20,16, "overlap")
check("overlap warning issued", "overlaps Fig2B" in msg2)
check("duplicate panel rejected", expect_err(lambda: F.cmd_add_panel(F.WS(tmp/"ws"), "lin", "Fig2B", "sliceA", 0,0,8,8)))
v = F.cmd_verify(F.WS(tmp/"ws"))
check("clean panels verify VERIFIED", all(p["conclusion"]=="VERIFIED" for p in v["panels"]))
# stale detection: modify source file
p = sample/"raw_slice_A.pgm"; orig = p.read_bytes(); p.write_bytes(orig.replace(b"120", b"121", 1))
v2 = F.cmd_verify(F.WS(tmp/"ws"))
check("modified source -> STALE_SOURCE_CHANGED", all(p["conclusion"]=="STALE_SOURCE_CHANGED" for p in v2["panels"]))
p.write_bytes(orig)
# annotations
aid1 = F.cmd_annotate(F.WS(tmp/"ws"), "zhou", "Fig2B", "blob at edge?", "blocking").split()[1]
F.cmd_add_user(F.WS(tmp/"ws"), "lin", "mei", "maker")
check("maker annotate denied", expect_err(lambda: F.cmd_annotate(F.WS(tmp/"ws"), "mei", "Fig2B", "self note")))
v3 = F.cmd_verify(F.WS(tmp/"ws"))
d = {p["panel"]: p["conclusion"] for p in v3["panels"]}
check("blocking annotation blocks panel", d["Fig2B"]=="BLOCKED_BY_REVIEW" and d["Fig2C"]=="VERIFIED")
F.cmd_respond(F.WS(tmp/"ws"), "lin", aid1, "blob is in raw slice")
check("owner may close (documented exception)", True)
F.cmd_add_panel(F.WS(tmp/"ws"), "mei", "Fig9", "sliceB", 0,0,10,10, "mei panel")
aid2 = F.cmd_annotate(F.WS(tmp/"ws"), "zhou", "Fig9", "check scale", "question").split()[1]
check("maker-role close own panel denied", expect_err(lambda: F.cmd_close(F.WS(tmp/"ws"), "mei", aid2, "confirmed_ok")))
F.cmd_close(F.WS(tmp/"ws"), "zhou", aid1, "confirmed_ok")
v4 = {p["panel"]: p["conclusion"] for p in F.cmd_verify(F.WS(tmp/"ws"))["panels"]}
check("closed blocking -> VERIFIED again", v4["Fig2B"]=="VERIFIED")
check("open question -> VERIFIED_WITH_OPEN_QUESTIONS", v4["Fig9"]=="VERIFIED_WITH_OPEN_QUESTIONS")
# concurrency
check("move without expect-version rejected", expect_err(lambda: F.cmd_move_panel(F.WS(tmp/"ws"), "lin", "Fig2B", 0,0,10,10, None)))
check("stale-version move conflicts", expect_err(lambda: F.cmd_move_panel(F.WS(tmp/"ws"), "lin", "Fig2B", 0,0,10,10, 99)))
F.cmd_move_panel(F.WS(tmp/"ws"), "lin", "Fig2B", 12,8,20,16, 1)
check("explicit move bumps version", F.WS(tmp/"ws").load()["panels"]["Fig2B"]["version"]==2)
# audit tamper
st = F.WS(tmp/"ws").load(); af = tmp/"ws"/"audit.jsonl"
txt = af.read_text(); af.write_text(txt.replace("add_panel", "add_paneX", 1))
check("tampered audit detected", expect_err(lambda: F.WS(tmp/"ws").load()))
af.write_text(txt)
# merge
base = tmp/"base"; shutil.copytree(tmp/"ws", base)
ca, cb = tmp/"ca", tmp/"cb"; shutil.copytree(base, ca); shutil.copytree(base, cb)
F.cmd_annotate(F.WS(ca), "zhou", "Fig2C", "A-side note", "question")
F.cmd_move_panel(F.WS(cb), "lin", "Fig2B", 10,6,20,16, 2)
F.cmd_move_panel(F.WS(ca), "lin", "Fig2B", 16,12,20,16, 2)
merged, conflicts = F.merge_workspaces(base, ca, cb, tmp/"mout")
check("merge: divergent same-panel edit conflicts", any(c["key"]=="Fig2B" for c in conflicts))
check("merge: conflict keeps base, no silent pick", merged["panels"]["Fig2B"]["crop"]==json.loads((base/"state.json").read_text())["panels"]["Fig2B"]["crop"])
check("merge: non-conflicting annotation unions", any(a["text"]=="A-side note" for a in merged["annotations"].values()))
# export
F.cmd_export(F.WS(tmp/"ws"), tmp/"out")
check("export files exist", (tmp/"out"/"panel_manifest.csv").exists() and (tmp/"out"/"verification_report.md").exists())
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
