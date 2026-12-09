#!/usr/bin/env python3
"""zhouxi-local-edit — mask-first pixel surgery + hash-chain versions.

Main path (see SKILL.md):
  python3 /skills/weekly-skill/scripts/run.py --case /input/case.json \
      --task /input/task.md --input-dir /input --out /app/output \
      --work /app/work --auto

--auto does, in order:
  1. discover inputs (refuses to overwrite a good result when the
     input dir holds no valid case/image)
  2. write a contract-complete provisional artifact set immediately
  3. derive rounds from case.json, or from the one flat agent file
     <work>/agent_fill.json when the case is free-text
  4. per round: pin parent by hash -> build mask -> pixel op ->
     composite -> save -> re-verify ON THE SAVED FILES
  5. build comparison image, edit record, version chain, result.json
  6. self-check: print MISSING list; exit 0 when result.json is
     written and verification passes, 1 only on verification FAIL

Verify-only mode (used by self-test tamper checks):
  run.py --verify-only --before A.png --after B.png --mask M.png
"""
import argparse
import json
import os
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from maskforge import build_mask          # noqa: E402
from pixelops import apply_op             # noqa: E402
from chain import Chain, sha256_file      # noqa: E402

IMG_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB"))


def save_rgb(arr, path):
    Image.fromarray(arr.astype(np.uint8), "RGB").save(path, format="PNG")


def diff_stats(before, after, mask):
    d = (np.abs(before.astype(np.int32) - after.astype(np.int32)).sum(axis=2) > 0)
    return {
        "mask_px": int(mask.sum()),
        "changed_inside_px": int((d & mask).sum()),
        "changed_outside_px": int((d & ~mask).sum()),
        "mean_abs_delta_inside": round(float(
            np.abs(before.astype(np.int32) - after.astype(np.int32))[mask].mean())
            if mask.any() else 0.0, 3),
    }


def verify_pair(before_path, after_path, mask):
    b, a = load_rgb(before_path), load_rgb(after_path)
    if b.shape != a.shape:
        return {"conclusion": "fail", "reason": f"shape mismatch {b.shape} vs {a.shape}",
                "changed_inside_px": 0, "changed_outside_px": -1, "mask_px": int(mask.sum())}
    s = diff_stats(b, a, mask)
    ok = s["changed_inside_px"] > 0 and s["changed_outside_px"] == 0
    return {**s, "conclusion": "pass" if ok else "fail",
            "reason": "target changed, outside-mask pixels identical" if ok
                      else "target unchanged or outside-mask drift detected"}


def discover(case_path, input_dir):
    case, images = None, []
    if case_path and os.path.isfile(case_path):
        try:
            case = json.load(open(case_path, encoding="utf-8"))
        except Exception:
            case = None
    if input_dir and os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            if name.lower().endswith(IMG_EXTS):
                images.append(os.path.join(input_dir, name))
    return case, images


def contract_fields(case):
    oc = (case or {}).get("output_contract") or {}
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        out = []
        for item in oc:
            out.append(item.get("name") or item.get("field") if isinstance(item, dict) else str(item))
        return [f for f in out if f]
    return []


def rounds_from_case(case):
    rounds = []
    for i, r in enumerate((case or {}).get("rounds") or [], 1):
        rounds.append({
            "round_id": r.get("round_id", f"r{i}"),
            "base_version": r.get("base_version"),
            "kind": r.get("kind", "recolor"),
            "bbox": r.get("bbox"),
            "from_color": r.get("from_color"),
            "to_color": r.get("to_color"),
            "label_text": r.get("label_text"),
            "shape": r.get("shape"),
            "asset": r.get("asset"),
            "pattern": r.get("pattern"),
            "text_color": r.get("text_color"),
            "target": r.get("target", ""),
            "description": r.get("description", ""),
        })
    return rounds


def rounds_from_agent_fill(path):
    """One flat file: keys round1_kind, round1_bbox, round1_to_color..."""
    if not os.path.isfile(path):
        return []
    flat = json.load(open(path, encoding="utf-8"))
    rounds, i = [], 1
    while f"round{i}_kind" in flat:
        p = f"round{i}_"
        rounds.append({
            "round_id": flat.get(p + "id", f"r{i}"),
            "base_version": flat.get(p + "base_version"),
            "kind": flat[p + "kind"],
            "bbox": flat.get(p + "bbox"),
            "from_color": flat.get(p + "from_color"),
            "to_color": flat.get(p + "to_color"),
            "label_text": flat.get(p + "label_text"),
            "shape": flat.get(p + "shape"),
            "asset": flat.get(p + "asset"),
            "pattern": flat.get(p + "pattern"),
            "text_color": flat.get(p + "text_color"),
            "target": flat.get(p + "target", ""),
            "description": flat.get(p + "description", ""),
        })
        i += 1
    return rounds


def write_provisional(out_dir, case_id, fields, base_path):
    os.makedirs(out_dir, exist_ok=True)
    result = {"case_id": case_id, "status": "partial",
              "note": "provisional artifact set; execution in progress"}
    for f in fields:
        result.setdefault(f, "pending execution")
    if base_path:
        try:
            save_rgb(load_rgb(base_path), os.path.join(out_dir, "edited.png"))
        except Exception:
            pass
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)


def make_comparison(base_path, final_path, dest):
    b, a = load_rgb(base_path), load_rgb(final_path)
    h = max(b.shape[0], a.shape[0])
    def pad(x):
        if x.shape[0] == h:
            return x
        return np.pad(x, ((0, h - x.shape[0]), (0, 0), (0, 0)), constant_values=255)
    b, a = pad(b), pad(a)
    d = (np.abs(b.astype(np.int32) - a.astype(np.int32)).sum(axis=2) > 0)
    overlay = b.copy()
    overlay[d] = [255, 0, 0]
    sep = np.full((h, 6, 3), 40, dtype=np.uint8)
    combo = np.concatenate([b, sep, a, sep, overlay], axis=1)
    img = Image.fromarray(combo.astype(np.uint8), "RGB")
    dr = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except Exception:
        font = ImageFont.load_default()
    w = b.shape[1]
    dr.text((8, 6), "BEFORE", fill=(200, 0, 0), font=font)
    dr.text((w + 14, 6), "AFTER", fill=(0, 130, 0), font=font)
    dr.text((2 * w + 20, 6), "CHANGED PX (red)", fill=(200, 0, 0), font=font)
    img.save(dest, format="PNG")
    return int(d.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--before"); ap.add_argument("--after"); ap.add_argument("--mask")
    args = ap.parse_args()

    if args.verify_only:
        mask = load_rgb(args.mask)[:, :, 0] > 127
        rep = verify_pair(args.before, args.after, mask)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["conclusion"] == "pass" else 1

    os.makedirs(args.work, exist_ok=True)
    case, images = discover(args.case, args.input_dir)
    result_path = os.path.join(args.out, "result.json")

    # Overwrite guard: no valid input + existing good result -> refuse.
    if case is None and not images:
        if os.path.isfile(result_path):
            try:
                old = json.load(open(result_path, encoding="utf-8"))
            except Exception:
                old = {}
            if old.get("status") == "complete":
                print("REFUSE_OVERWRITE: input dir has no valid case.json or image; "
                      "existing complete result.json preserved.", file=sys.stderr)
                return 2
        print("ERROR: no valid case.json and no input image found.", file=sys.stderr)
        return 2

    case = case or {}
    case_id = case.get("case_id", "unknown-case")
    fields = contract_fields(case)
    base_name = case.get("base_image")
    base_path = None
    if base_name and os.path.isfile(os.path.join(args.input_dir, base_name)):
        base_path = os.path.join(args.input_dir, base_name)
    elif images:
        base_path = images[0]

    write_provisional(args.out, case_id, fields, base_path)

    rounds = rounds_from_case(case)
    fill_path = os.path.join(args.work, "agent_fill.json")
    if not rounds:
        rounds = rounds_from_agent_fill(fill_path)

    chain = Chain(os.path.join(args.work, "versions"))
    round_records, checks = [], []
    status = "complete"

    if base_path is None:
        status = "partial"
        checks.append({"check": "base_image_found", "conclusion": "fail",
                       "reason": "no input image discovered"})
    else:
        v0_path = os.path.join(args.work, "v0.png")
        save_rgb(load_rgb(base_path), v0_path)
        chain.register("v0", v0_path, None, "original base figure")
        checks.append({"check": "base_image_found", "conclusion": "pass",
                       "reason": os.path.basename(base_path)})

    prev_version = "v0"
    final_version = "v0"
    for idx, rnd in enumerate(rounds, 1):
        rid = rnd["round_id"]
        parent = rnd.get("base_version") or prev_version
        rec = {"round_id": rid, "base_version": parent, "kind": rnd["kind"],
               "target": rnd.get("target", ""), "description": rnd.get("description", "")}
        if parent not in chain.entries:
            rec.update({"conclusion": "fail",
                        "reason": f"designated base version '{parent}' not in chain"})
            round_records.append(rec); status = "partial"; continue
        if not chain.check_parent(parent):
            rec.update({"conclusion": "fail",
                        "reason": "parent hash mismatch; refusing to build on drifted base"})
            round_records.append(rec); status = "partial"; continue
        if not rnd.get("bbox"):
            rec.update({"conclusion": "fail",
                        "reason": "round has no bbox; agent must set bbox in agent_fill.json"})
            round_records.append(rec); status = "partial"; continue
        parent_path = chain.path_of(parent)
        arr = load_rgb(parent_path)
        mask = build_mask(arr, rnd["kind"], rnd["bbox"], rnd.get("from_color"))
        edited = apply_op(arr, mask, rnd, args.input_dir)
        out_arr = np.where(mask[:, :, None], edited, arr)
        new_version = f"v{idx}"
        new_path = os.path.join(args.work, f"{new_version}.png")
        mask_path = os.path.join(args.work, f"mask_{rid}.png")
        save_rgb(out_arr, new_path)
        save_rgb((mask * 255).astype(np.uint8)[:, :, None].repeat(3, axis=2), mask_path)
        summary = (f"{rnd['kind']} on {rnd.get('target') or rid}: "
                   f"{rnd.get('from_color') or ''} -> "
                   f"{rnd.get('to_color') or rnd.get('label_text') or rnd.get('shape') or rnd.get('asset') or ''}")
        entry = chain.register(new_version, new_path, parent, summary)
        ver = verify_pair(parent_path, new_path, mask)
        rec.update({"new_version": new_version, "parent_sha256": entry["parent_sha256"],
                    "sha256": entry["sha256"], "mask_file": os.path.basename(mask_path),
                    "verification": ver, "conclusion": ver["conclusion"],
                    "reason": ver["reason"]})
        checks.append({"check": f"round_{rid}_pixel_verification",
                       "conclusion": ver["conclusion"], "reason": ver["reason"]})
        if ver["conclusion"] != "pass":
            status = "partial"
        round_records.append(rec)
        prev_version = new_version
        final_version = new_version

    if not rounds:
        status = "partial"
        checks.append({"check": "rounds_defined", "conclusion": "fail",
                       "reason": "no rounds in case.json and no agent_fill.json rounds; "
                                 "agent must fill <work>/agent_fill.json (flat roundN_* keys) and rerun"})

    # Inheritance proof: final vs its parent outside final mask == 0 is
    # already per-round; additionally prove rollback restores v0 bytes.
    rollback = None
    if "v0" in chain.entries and len(chain.order) > 1:
        rollback = chain.rollback("v0", os.path.join(args.work, "rollback_v0.png"))
        checks.append({"check": "rollback_to_v0_hash_match",
                       "conclusion": rollback["conclusion"],
                       "reason": f"restored sha256 {rollback['sha256'][:16]}..."})

    # Deliverables
    edited_name = comparison_name = None
    total_changed = 0
    if base_path and final_version in chain.entries:
        edited_name = "edited.png"
        shutil.copyfile(chain.path_of(final_version), os.path.join(args.out, edited_name))
        comparison_name = "comparison.png"
        total_changed = make_comparison(chain.path_of("v0"), chain.path_of(final_version),
                                        os.path.join(args.out, comparison_name))
        for vid in chain.order:
            shutil.copyfile(chain.path_of(vid), os.path.join(args.out, f"figure_{vid}.png"))

    chain_json = chain.to_json()
    with open(os.path.join(args.out, "version_chain.json"), "w", encoding="utf-8") as fh:
        json.dump(chain_json, fh, ensure_ascii=False, indent=2)

    lines = [f"# Edit record — {case_id}", "",
             f"Base: `{os.path.basename(base_path) if base_path else 'none'}` "
             f"(v0 sha256 `{chain.entries['v0']['sha256'][:16]}...`)" if "v0" in chain.entries else "Base: none",
             f"Final version: {final_version}; total changed pixels vs base: {total_changed}", "",
             "| Round | Base (hash-pinned) | Kind | Target | Mask px | Changed inside | Changed outside | Conclusion |",
             "|---|---|---|---|---|---|---|---|"]
    for r in round_records:
        v = r.get("verification", {})
        lines.append(f"| {r['round_id']} | {r['base_version']} | {r['kind']} | {r.get('target','')} "
                     f"| {v.get('mask_px','-')} | {v.get('changed_inside_px','-')} "
                     f"| {v.get('changed_outside_px','-')} | {r['conclusion']} |")
        lines.append(f"  - {r.get('description','')} {r.get('reason','')}")
    lines += ["", "Protection rule: pixels outside each round's mask are composited "
              "from the parent version unchanged and re-verified on the saved files; "
              "changed_outside_px must be 0. Rollback: any version restores by SHA-256 "
              "from version_chain.json."]
    with open(os.path.join(args.out, "edit_record.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    all_pass = all(c["conclusion"] == "pass" for c in checks) and bool(round_records) \
        and all(r["conclusion"] == "pass" for r in round_records)
    if not all_pass:
        status = "partial"

    computed = {
        "case_id": case_id,
        "status": status,
        "edited_image": edited_name,
        "comparison_image": comparison_name,
        "edit_record": "edit_record.md",
        "version_chain": "version_chain.json",
        "final_version": final_version,
        "rounds": round_records,
        "verification": {"all_pass": all_pass, "checks": checks,
                         "rollback": rollback, "total_changed_px_vs_base": total_changed},
        "summary": (f"{len(round_records)} round(s); final {final_version}; "
                    f"outside-mask drift 0 px in every passed round; "
                    f"status {status}."),
    }
    result = dict(computed)
    for f in fields:
        if f not in result or result[f] in (None, ""):
            result[f] = computed.get(f, f"see edit_record.md / version_chain.json ({f})")

    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    missing = []
    for f in ["case_id"] + fields:
        if f not in result or result[f] in (None, "", "pending execution"):
            missing.append(f)
    for art in ["edited.png", "comparison.png", "edit_record.md", "version_chain.json"]:
        if not os.path.isfile(os.path.join(args.out, art)):
            missing.append(art)
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    print(f"status={status} all_pass={all_pass} rounds={len(round_records)} "
          f"final={final_version} changed_vs_base={total_changed}px")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
