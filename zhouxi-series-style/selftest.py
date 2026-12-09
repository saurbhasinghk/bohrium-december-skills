#!/usr/bin/env python3
"""Self-test: CRISPR series with three injected style drifts.

Runs --auto then --build against sample_case.json, after injecting
traps into the fill: (1) Cas9 in figB tinted #2f70a8 (palette drift),
(2) cell glyph in figC scaled 1.3x, (3) sequencer label at 11pt.
Also measures a synthetic reference PNG to exercise fingerprint
measurement. Prints PASS/FAIL lines; exit 0 only if all pass.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def run(*argv):
    p = subprocess.run([sys.executable] + list(argv),
                       capture_output=True, text=True)
    print(p.stdout.strip())
    if p.returncode not in (0, 1) or "Traceback" in p.stderr:
        print(p.stderr[-2000:])
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="series-style-selftest-")
    work, out = os.path.join(tmp, "work"), os.path.join(tmp, "output")
    case = os.path.join(HERE, "sample_case.json")
    task = os.path.join(HERE, "sample_task.md")
    pipe = os.path.join(HERE, "pipeline.py")

    print("== step 1: --auto ==")
    run(pipe, "--auto", "--case", case, "--task", task,
        "--work", work, "--out", out)
    assert os.path.exists(os.path.join(out, "result.json")), "auto result missing"

    print("== step 2: inject traps into agent_fill.json ==")
    fill_path = os.path.join(work, "agent_fill.json")
    fill = json.load(open(fill_path, encoding="utf-8"))
    for fig in fill["figures"]:
        fig["arrows"] = [[fig["objects"][i]["name"], fig["objects"][i + 1]["name"]]
                         for i in range(len(fig["objects"]) - 1)]
        fig["expected_labels"] = [o["label"] for o in fig["objects"]]
        for o in fig["objects"]:
            if fig["id"] == "figB_transfection" and o["name"] == "cas9":
                o["color_hex"] = "#81b3c9"   # trap 1: palette drift
            if fig["id"] == "figC_validation" and o["name"] == "cell":
                o["scale"] = 1.3             # trap 2: glyph scale drift
            if fig["id"] == "figC_validation" and o["name"] == "sequencer":
                o["font_pt"] = 11            # trap 3: font size drift
    json.dump(fill, open(fill_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    print("== step 3: --build ==")
    p = run(pipe, "--build", "--case", case, "--task", task,
            "--fill", fill_path, "--work", work, "--out", out)

    print("== step 4: verify ==")
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    audit = json.load(open(os.path.join(out, "audit_report.json"), encoding="utf-8"))
    ok = True
    checks = []
    checks.append(("case_id verbatim", result["case_id"] == "sample-crispr-series-001"))
    for f in ("status", "figure_files", "style_config", "asset_mapping",
              "verification", "summary", "limitations"):
        checks.append(("contract field %s" % f, f in result))
    for fid in ("figA_sgrna_design", "figB_transfection", "figC_validation"):
        checks.append(("%s.png exists" % fid,
                       os.path.exists(os.path.join(out, fid + ".png"))))
        checks.append(("%s.svg exists" % fid,
                       os.path.exists(os.path.join(out, fid + ".svg"))))
        a = audit["audit"]["figures"][fid]
        checks.append(("%s pixel audit PASS (size %dx%d, non_bg %.4f, max_dE %.2f)"
                       % (fid, a["width"], a["height"], a["non_bg_ratio"],
                          a["max_delta_e"]), a["conclusion"] == "PASS"))
    corr = [o for o in result["object_records"] if o["conclusion"] == "CORRECTED"]
    checks.append(("3 traps corrected (got %d)" % len(corr), len(corr) == 3))
    for o in corr:
        print("  CORRECTED %s/%s: %s" % (o["figure"], o["object"], o["reason"]))
    checks.append(("cross-figure consistency PASS",
                   all(c["conclusion"] == "PASS"
                       for c in audit["audit"]["cross_figure"])))
    checks.append(("MISSING empty", result["missing"] == []))
    checks.append(("build exit 0", p.returncode == 0))

    print("== step 5: fingerprint measurement on a reference PNG ==")
    sys.path.insert(0, HERE)
    from serieskit.dna import measure_dominant_colors
    dom = measure_dominant_colors(os.path.join(out, "figA_sgrna_design.png"))
    print("  figA dominant:", dom)
    checks.append(("dominant colors measured", len(dom) >= 3))

    for name, passed in checks:
        print(("PASS " if passed else "FAIL ") + name)
        ok = ok and passed
    print("SELFTEST %s (workdir %s)" % ("PASS" if ok else "FAIL", tmp))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
