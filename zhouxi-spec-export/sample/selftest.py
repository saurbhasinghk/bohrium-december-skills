#!/usr/bin/env python3
"""Self-test suite for zhouxi-spec-export.

Runs the real pipeline on the bundled sample plus deliberately
non-compliant inputs (wrong size, low dpi, Type3 fonts, missing
font, tiny raster, clipped text, tampered preflight) and asserts
each defect is detected with a per-check conclusion.  Prints
PASS/FAIL per assertion and exits nonzero on any failure.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import figure_audit  # noqa: E402
import readers  # noqa: E402
import repair_loop  # noqa: E402
import spec_compiler  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")


def run_cli(*argv):
    return subprocess.run([sys.executable] + list(argv),
                          capture_output=True, text=True, timeout=600)


def load(p):
    return json.load(open(p, encoding="utf-8"))


def main():
    tmp = tempfile.mkdtemp(prefix="spec-export-selftest-")
    sample = os.path.join(ROOT, "sample")
    try:
        # --- 1. Main path: CMYK TIFF 600 dpi via --auto -----------------
        in_dir = os.path.join(tmp, "in")
        os.makedirs(in_dir)
        for f in ("case.json", "requirements_tiff.json", "dose_heatmap_figure.py"):
            shutil.copy(os.path.join(sample, f), in_dir)
        open(os.path.join(in_dir, "task.md"), "w").write("Export to spec.\n")
        out1, work1 = os.path.join(tmp, "out1"), os.path.join(tmp, "work1")
        r = run_cli(os.path.join(ROOT, "spec_export_pipeline.py"), "--auto",
                    "--case", os.path.join(in_dir, "case.json"),
                    "--task", os.path.join(in_dir, "task.md"),
                    "--input-dir", in_dir, "--out", out1, "--work", work1)
        check("auto exit 0", r.returncode == 0, r.stdout.strip()[-120:])
        check("auto MISSING empty", "MISSING: []" in r.stdout)
        check("auto SELF_CHECK PASS", "SELF_CHECK: PASS" in r.stdout)
        pre = load(os.path.join(out1, "preflight.json"))
        res = load(os.path.join(out1, "result.json"))
        check("TIFF all_pass", pre["all_pass"] is True, str(pre["failed_checks"]))
        check("TIFF dual readers agree", pre["dual_reader"]["agree"] is True)
        check("TIFF mode CMYK measured", pre["measured_raw"]["color_mode"] == "cmyk")
        check("TIFF 600dpi measured", pre["measured_raw"]["dpi"] == 600.0)
        check("TIFF clipping repaired",
              pre["figure_audit"]["clipping_overflow_before_px"] > 0
              and pre["figure_audit"]["clipping_overflow_after_fix_px"] == 0,
              f"{pre['figure_audit']['clipping_overflow_before_px']} -> "
              f"{pre['figure_audit']['clipping_overflow_after_fix_px']}")
        check("result case_id verbatim",
              res["case_id"] == "SAMPLE-ZHOUXI-SPEC-EXPORT-001")
        check("result contract complete",
              all(k in res for k in load(os.path.join(in_dir, "case.json"))["output_contract"])
              and res["unfilled_contract_fields"] == [])
        check("result status completed", res["status"] == "completed")
        check("every check concluded",
              all(("PASS" in v or "FAIL" in v) for v in pre["conclusions"].values()))
        from PIL import Image
        img = Image.open(os.path.join(out1, "fig_dose_heatmap.tiff"))
        check("TIFF opens in Pillow at spec pixels",
              abs(img.width - 4016) <= 2 and abs(img.height - 2008) <= 2,
              f"{img.width}x{img.height}")
        v = run_cli(os.path.join(ROOT, "spec_export_pipeline.py"), "verify",
                    "--case", os.path.join(in_dir, "case.json"),
                    "--out", out1, "--work", work1)
        check("verify PASS exit 0", v.returncode == 0 and "VERIFY: PASS" in v.stdout)

        # --- 2. Determinism of checks -----------------------------------
        out1b, work1b = os.path.join(tmp, "out1b"), os.path.join(tmp, "work1b")
        run_cli(os.path.join(ROOT, "spec_export_pipeline.py"), "--auto",
                "--case", os.path.join(in_dir, "case.json"),
                "--task", os.path.join(in_dir, "task.md"),
                "--input-dir", in_dir, "--out", out1b, "--work", work1b)
        pre_b = load(os.path.join(out1b, "preflight.json"))
        check("deterministic checks",
              {k: (c["pass"], str(c["measured"])) for k, c in pre["checks"].items()}
              == {k: (c["pass"], str(c["measured"])) for k, c in pre_b["checks"].items()})

        # --- 3. Guard: mis-pointed input must not overwrite -------------
        before = open(os.path.join(out1, "result.json"), "rb").read()
        r = run_cli(os.path.join(ROOT, "spec_export_pipeline.py"), "--auto",
                    "--case", os.path.join(tmp, "nope", "case.json"),
                    "--task", os.path.join(tmp, "nope", "task.md"),
                    "--input-dir", os.path.join(tmp, "nope"),
                    "--out", out1, "--work", os.path.join(tmp, "work-guard"))
        after = open(os.path.join(out1, "result.json"), "rb").read()
        check("guard preserves good output",
              r.returncode == 0 and "PRESERVED_EXISTING_GOOD_OUTPUT" in r.stdout
              and before == after)

        # --- 4. PDF + EPS via legacy positional entry -------------------
        for req_name, fmt in (("requirements_pdf.json", "pdf"),
                              ("requirements_eps.json", "eps")):
            od = os.path.join(tmp, f"out-{fmt}")
            r = run_cli(os.path.join(ROOT, "export_artwork.py"),
                        os.path.join(sample, req_name),
                        os.path.join(sample, "dose_heatmap_figure.py"), od)
            p = load(os.path.join(od, "preflight.json"))
            check(f"{fmt} legacy all_pass", r.returncode == 0 and p["all_pass"],
                  str(p["failed_checks"]))
            check(f"{fmt} fonts embedded measured",
                  p["checks"]["fonts_embedded"]["pass"] is True)
            check(f"{fmt} text presence measured",
                  p["checks"]["text_presence"]["pass"] is True,
                  str(p["checks"]["text_presence"]["measured"])[:120])
            check(f"{fmt} stroked min linewidth >= 0.75",
                  p["measured_raw"]["min_linewidth_pt"] >= 0.75,
                  str(p["measured_raw"]["min_linewidth_pt"]))

        # --- 5. CMYK PDF conversion -------------------------------------
        spec = spec_compiler.compile_spec(
            {"file_name": "c.pdf", "format": "pdf", "width_mm": 170,
             "height_mm": 85, "dpi": 300, "color_mode": "cmyk",
             "font": "DejaVu Sans", "min_linewidth_pt": 0.75,
             "min_raster_dpi": 300})
        job = {"job_id": "job-1",
               "figure_path": os.path.join(sample, "dose_heatmap_figure.py"),
               "figure_kind": "script"}
        rr = repair_loop.run_job(job, spec, os.path.join(tmp, "cw"),
                                 os.path.join(tmp, "co"))
        check("CMYK PDF all_pass", rr["all_pass"], str(rr["failed_checks"]))
        check("CMYK PDF measured cmyk", rr["measured"]["color_mode"] == "cmyk")

        # --- 6. Non-compliant existing files: audit must detect ---------
        spec_tiff = spec_compiler.compile_spec(
            load(os.path.join(sample, "requirements_tiff.json")))
        bad_tiff = os.path.join(tmp, "bad.tiff")
        Image.new("RGB", (400, 300), (200, 30, 30)).save(
            bad_tiff, dpi=(72, 72), compression="jpeg")
        rep = repair_loop.audit_existing_file(bad_tiff, spec_tiff)
        for cname in ("pixel_width", "dpi", "color_mode", "compression",
                      "physical_width_mm"):
            check(f"bad TIFF detects {cname}",
                  rep["checks"][cname]["pass"] is False
                  and "fix:" in rep["conclusions"][cname],
                  str(rep["checks"][cname]["measured"]))
        check("bad TIFF all_pass false", rep["all_pass"] is False)

        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        matplotlib.rcParams["pdf.fonttype"] = 3
        fig, ax = plt.subplots()
        ax.plot([0, 1], [0, 1])
        ax.set_title("Type3 trap")
        bad_pdf = os.path.join(tmp, "bad.pdf")
        fig.savefig(bad_pdf)
        plt.close(fig)
        spec_pdf = spec_compiler.compile_spec(
            load(os.path.join(sample, "requirements_pdf.json")))
        rep = repair_loop.audit_existing_file(bad_pdf, spec_pdf)
        check("Type3 PDF detects fonts_embedded fail",
              rep["checks"]["fonts_embedded"]["pass"] is False
              and rep["measured_raw"]["has_type3"] is True)

        # --- 7. Missing font: honest failure, not a fake pass -----------
        spec_nf = spec_compiler.compile_spec(
            {"file_name": "nf.pdf", "format": "pdf", "width_mm": 120,
             "height_mm": 80, "dpi": 300, "color_mode": "rgb",
             "font": "NoSuchFontXYZ", "min_raster_dpi": 100})
        rr = repair_loop.run_job(job, spec_nf, os.path.join(tmp, "nfw"),
                                 os.path.join(tmp, "nfo"))
        check("missing font fails font_family honestly",
              rr["preflight"]["checks"]["font_family"]["pass"] is False
              and "not installed" in rr["preflight"]["checks"]["font_family"]["verdict"])
        check("missing font still exports readable file",
              rr["preflight"]["checks"]["readable"]["pass"] is True)

        # --- 8. Tiny raster: effective dpi failure ----------------------
        tiny = os.path.join(tmp, "tiny_fig.py")
        open(tiny, "w").write(
            "import matplotlib\nmatplotlib.use('Agg')\n"
            "import matplotlib.pyplot as plt\nimport numpy as np\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots()\n"
            "    ax.imshow(np.zeros((20, 20)))\n"
            "    ax.set_title('tiny raster')\n"
            "    return fig\n")
        spec_tr = spec_compiler.compile_spec(
            {"file_name": "tr.pdf", "format": "pdf", "width_mm": 170,
             "height_mm": 85, "dpi": 300, "color_mode": "rgb",
             "font": "DejaVu Sans", "min_raster_dpi": 300})
        rr = repair_loop.run_job({"job_id": "job-1", "figure_path": tiny,
                                  "figure_kind": "script"},
                                 spec_tr, os.path.join(tmp, "trw"),
                                 os.path.join(tmp, "tro"))
        check("tiny raster effective-dpi fail detected",
              rr["preflight"]["checks"]["raster_effective_dpi"]["pass"] is False,
              str(rr["preflight"]["checks"]["raster_effective_dpi"]["measured"]))

        # --- 9. Clipping trap: detected pre-fix, repaired ---------------
        clip = os.path.join(tmp, "clip_fig.py")
        open(clip, "w").write(
            "import matplotlib\nmatplotlib.use('Agg')\n"
            "import matplotlib.pyplot as plt\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots()\n"
            "    ax.plot([0, 1], [0, 1])\n"
            "    fig.text(0.995, 0.5, 'EDGE LABEL THAT OVERFLOWS', ha='left')\n"
            "    return fig\n")
        fig = figure_audit.load_figure(clip)
        spec_c = spec_compiler.compile_spec(
            {"file_name": "c.tiff", "format": "tiff", "width_mm": 120,
             "height_mm": 80, "dpi": 150, "color_mode": "rgb",
             "compression": "lzw", "font": "DejaVu Sans"})
        fig.set_size_inches(spec_c["width_in"], spec_c["height_in"])
        fig.set_dpi(spec_c["dpi"])
        ov, _off = figure_audit.clipping_overflow_px(fig)
        check("clipping trap detected pre-fix", ov > 0, f"overflow={ov}")
        plt.close(fig)

        # --- 10. Unfillable contract field -> partial + MISSING ---------
        case2 = load(os.path.join(in_dir, "case.json"))
        case2["output_contract"] = case2["output_contract"] + ["journal_submission_id"]
        in2 = os.path.join(tmp, "in2")
        shutil.copytree(in_dir, in2)
        json.dump(case2, open(os.path.join(in2, "case.json"), "w"))
        out2, work2 = os.path.join(tmp, "out2"), os.path.join(tmp, "work2")
        r = run_cli(os.path.join(ROOT, "spec_export_pipeline.py"), "--auto",
                    "--case", os.path.join(in2, "case.json"),
                    "--task", os.path.join(in2, "task.md"),
                    "--input-dir", in2, "--out", out2, "--work", work2)
        res2 = load(os.path.join(out2, "result.json"))
        check("unfillable field partial + MISSING",
              res2["status"] == "partial"
              and res2["journal_submission_id"] is None
              and "journal_submission_id" in r.stdout)

        # --- 11. Tampered preflight: verify must FAIL -------------------
        tamper = load(os.path.join(out1, "preflight.json"))
        tamper["checks"]["dpi"]["pass"] = False
        tamper["checks"]["dpi"]["measured"] = 72
        json.dump(tamper, open(os.path.join(out1, "preflight.json"), "w"))
        v = run_cli(os.path.join(ROOT, "spec_export_pipeline.py"), "verify",
                    "--case", os.path.join(in_dir, "case.json"),
                    "--out", out1, "--work", work1)
        check("tampered preflight verify FAIL nonzero",
              v.returncode == 1 and "VERIFY: FAIL" in v.stdout)

        # --- 12. Raster source: honest upscale disclosure ---------------
        src_png = os.path.join(tmp, "src.png")
        Image.new("RGB", (300, 200), (40, 90, 160)).save(src_png)
        spec_img = spec_compiler.compile_spec(
            {"file_name": "img.tiff", "format": "tiff", "width_mm": 170,
             "height_mm": 85, "dpi": 300, "color_mode": "rgb",
             "compression": "lzw", "min_raster_dpi": 300})
        rr = repair_loop.run_job({"job_id": "job-1", "figure_path": src_png,
                                  "figure_kind": "image"},
                                 spec_img, os.path.join(tmp, "iw"),
                                 os.path.join(tmp, "io"))
        check("raster source upscale disclosed + eff-dpi fail",
              any("does not restore" in n or "disclosed" in n
                  for n in rr["preflight"]["render_notes"])
              and rr["preflight"]["checks"]["raster_effective_dpi"]["pass"] is False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} assertions passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
