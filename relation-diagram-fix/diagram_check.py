#!/usr/bin/env python3
"""diagram_check.py — structural checker + layered re-layout for relation diagrams.

Operates on a diagram described as JSON:

    {
      "nodes": [{"id": "A", "label": "Ligand", "x": 0, "y": 0, "w": 120, "h": 44}],
      "edges": [{"id": "e1", "from": "A", "to": "B", "label": "binds",
                 "label_x": 60, "label_y": 90, "head": "arrow"}]
    }

Node x/y is the top-left corner of the node box; w/h default to 120/44.
Edge label_x/label_y is the label anchor point (optional).
Edge head: "arrow" (default), "none", "bar" (inhibition), "circle", ...

Usage:
    python3 diagram_check.py check  <diagram.json> [--label-max-dist 40]
    python3 diagram_check.py layout <diagram.json> <out.svg> [--vertical]

check  prints a JSON report: dangling endpoints, self-loops, duplicate
       edges, reversed edge pairs, detached labels, edge crossings,
       mixed arrowhead styles, isolated nodes.
layout assigns layers by longest path (cycles broken deterministically),
       orders nodes within a layer to reduce crossings, and writes an
       SVG with boxes, arrowheads and edge labels. Direction and
       endpoints are copied from the input unchanged — layout never
       alters scientific meaning.

Stdlib only. Exit code: check -> 0 if no errors, 1 if errors found.
"""

import json
import math
import sys
from collections import defaultdict

DEFAULT_W, DEFAULT_H = 120.0, 44.0


def load(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    nodes = {}
    for n in data.get("nodes", []):
        nodes[n["id"]] = {
            "id": n["id"],
            "label": n.get("label", n["id"]),
            "x": float(n.get("x", 0.0)),
            "y": float(n.get("y", 0.0)),
            "w": float(n.get("w", DEFAULT_W)),
            "h": float(n.get("h", DEFAULT_H)),
        }
    edges = []
    for i, e in enumerate(data.get("edges", [])):
        edges.append({
            "id": e.get("id", f"e{i + 1}"),
            "from": e.get("from"),
            "to": e.get("to"),
            "label": e.get("label", ""),
            "label_x": e.get("label_x"),
            "label_y": e.get("label_y"),
            "head": e.get("head", "arrow"),
        })
    return nodes, edges


def center(node):
    return (node["x"] + node["w"] / 2.0, node["y"] + node["h"] / 2.0)


def seg_point_dist(p, a, b):
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def segments_cross(p1, p2, p3, p4):
    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(v) < 1e-9:
            return 0
        return 1 if v > 0 else -1

    o1, o2 = orient(p1, p2, p3), orient(p1, p2, p4)
    o3, o4 = orient(p3, p4, p1), orient(p3, p4, p2)
    return o1 * o2 < 0 and o3 * o4 < 0


def check(nodes, edges, label_max_dist):
    errors, warnings = [], []

    # Dangling endpoints and self-loops.
    valid = []
    for e in edges:
        bad = [end for end in ("from", "to") if e[end] not in nodes]
        if bad:
            errors.append({
                "type": "dangling_endpoint", "edge": e["id"],
                "detail": f"edge {e['id']} endpoint(s) {bad} reference "
                          f"missing node(s): "
                          f"{[e[b] for b in bad]}"})
            continue
        if e["from"] == e["to"]:
            warnings.append({
                "type": "self_loop", "edge": e["id"],
                "detail": f"edge {e['id']} loops from {e['from']} to itself; "
                          f"confirm this is intended (e.g. autocrine feedback)"})
        valid.append(e)

    # Duplicate directed edges.
    seen = {}
    for e in valid:
        key = (e["from"], e["to"])
        if key in seen:
            errors.append({
                "type": "duplicate_edge", "edge": e["id"],
                "detail": f"edges {seen[key]} and {e['id']} both run "
                          f"{e['from']} -> {e['to']}"})
        else:
            seen[key] = e["id"]

    # Reversed pairs: A->B and B->A both present. Legitimate for feedback,
    # but the classic symptom of one arrow drawn backwards — flag, don't fix.
    reported = set()
    for e in valid:
        rev = seen.get((e["to"], e["from"]))
        if rev and e["id"] not in reported and rev not in reported:
            warnings.append({
                "type": "reversed_pair", "edge": e["id"],
                "detail": f"edges {e['id']} ({e['from']} -> {e['to']}) and "
                          f"{rev} ({e['to']} -> {e['from']}) form a reversed "
                          f"pair; verify against the caption/text that both "
                          f"directions are intended before keeping either"})
            reported.add(e["id"])
            reported.add(rev)

    # Detached labels.
    for e in valid:
        if e["label_x"] is None or e["label_y"] is None:
            if e["label"]:
                warnings.append({
                    "type": "label_position_unknown", "edge": e["id"],
                    "detail": f"edge {e['id']} label '{e['label']}' has no "
                              f"recorded position; proximity cannot be checked"})
            continue
        d = seg_point_dist((float(e["label_x"]), float(e["label_y"])),
                           center(nodes[e["from"]]), center(nodes[e["to"]]))
        if d > label_max_dist:
            warnings.append({
                "type": "detached_label", "edge": e["id"],
                "detail": f"edge {e['id']} label '{e['label']}' is {d:.0f}px "
                          f"from its line (limit {label_max_dist:.0f}px); "
                          f"readers may attach it to the wrong arrow"})

    # Crossings between edges that share no endpoint.
    crossings = []
    for i in range(len(valid)):
        for j in range(i + 1, len(valid)):
            a, b = valid[i], valid[j]
            if {a["from"], a["to"]} & {b["from"], b["to"]}:
                continue
            if segments_cross(center(nodes[a["from"]]), center(nodes[a["to"]]),
                              center(nodes[b["from"]]), center(nodes[b["to"]])):
                crossings.append([a["id"], b["id"]])
    if crossings:
        warnings.append({
            "type": "edge_crossings", "count": len(crossings),
            "detail": f"{len(crossings)} crossing pair(s): "
                      + ", ".join(f"{a}x{b}" for a, b in crossings)
                      + "; consider re-layout (reorder nodes, reroute) "
                        "without changing endpoints or direction"})

    # Arrowhead style consistency (same relation class should look same;
    # mixed styles overall are fine only if they encode different meanings).
    heads = defaultdict(list)
    for e in valid:
        heads[e["head"]].append(e["id"])
    if len(heads) > 1:
        warnings.append({
            "type": "mixed_arrowheads",
            "detail": "arrowhead styles in use: "
                      + "; ".join(f"{h} ({', '.join(ids)})"
                                  for h, ids in sorted(heads.items()))
                      + "; confirm each style encodes a distinct meaning "
                        "(e.g. arrow=activates, bar=inhibits) and is used "
                        "consistently for that meaning"})

    # Isolated nodes.
    touched = set()
    for e in valid:
        touched.add(e["from"])
        touched.add(e["to"])
    for nid in nodes:
        if nid not in touched:
            warnings.append({
                "type": "isolated_node", "node": nid,
                "detail": f"node {nid} ('{nodes[nid]['label']}') has no "
                          f"edges; either a missing arrow or a node that "
                          f"should not be in the diagram — do not delete "
                          f"without author confirmation"})

    return {
        "nodes": len(nodes), "edges": len(edges),
        "valid_edges": len(valid),
        "crossing_count": len(crossings),
        "errors": errors, "warnings": warnings,
        "ok": not errors,
    }


def assign_layers(nodes, edges):
    """Longest-path layering. Cycles: nodes in a cycle get layered by
    iterative relaxation capped at N passes, then leftover nodes are
    appended in input order — deterministic and total."""
    ids = list(nodes)
    layer = {i: 0 for i in ids}
    preds = defaultdict(set)
    succs = defaultdict(set)
    for e in edges:
        if e["from"] in nodes and e["to"] in nodes and e["from"] != e["to"]:
            preds[e["to"]].add(e["from"])
            succs[e["from"]].add(e["to"])
    for _ in range(len(ids) + 1):
        changed = False
        for nid in ids:
            if preds[nid]:
                want = max(layer[p] for p in preds[nid]) + 1
                if want > layer[nid]:
                    layer[nid] = want
                    changed = True
        if not changed:
            break
    layers = defaultdict(list)
    for nid in ids:
        layers[layer[nid]].append(nid)
    return [layers[k] for k in sorted(layers)], preds, succs


def order_layers(layers, preds, succs):
    """One barycenter sweep down then up to reduce crossings."""
    pos = {}
    for li, layer in enumerate(layers):
        for i, nid in enumerate(layer):
            pos[nid] = i

    def bary(nid, neighbours):
        vals = [pos[n] for n in neighbours if n in pos]
        return sum(vals) / len(vals) if vals else pos[nid]

    for li in range(1, len(layers)):
        layers[li].sort(key=lambda n: bary(n, preds[n]))
        for i, nid in enumerate(layers[li]):
            pos[nid] = i
    for li in range(len(layers) - 2, -1, -1):
        layers[li].sort(key=lambda n: bary(n, succs[n]))
        for i, nid in enumerate(layers[li]):
            pos[nid] = i
    return layers


def esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def layout_svg(nodes, edges, vertical=False):
    valid = [e for e in edges if e["from"] in nodes and e["to"] in nodes]
    layers, preds, succs = assign_layers(nodes, valid)
    layers = order_layers(layers, preds, succs)

    gap_main, gap_cross, margin = 90.0, 36.0, 30.0
    # Position: layer index along main axis, order along cross axis.
    placed = {}
    max_cross = 0.0
    for li, layer in enumerate(layers):
        cross = margin
        for nid in layer:
            n = nodes[nid]
            main = margin + li * (max(n["w"], n["h"]) + gap_main)
            if vertical:
                placed[nid] = (cross, main)
            else:
                placed[nid] = (main, cross)
            cross += (n["h"] if vertical else n["w"]) + gap_cross
        max_cross = max(max_cross, cross)
    main_extent = margin + len(layers) * (160.0 + gap_main)
    width = max_cross if vertical else main_extent
    height = main_extent if vertical else max_cross

    def box(nid):
        x, y = placed[nid]
        return x, y, nodes[nid]["w"], nodes[nid]["h"]

    def edge_points(e):
        fx, fy, fw, fh = box(e["from"])
        tx, ty, tw, th = box(e["to"])
        if vertical:
            return (fx + fw / 2, fy + fh), (tx + tw / 2, ty)
        return (fx + fw, fy + fh / 2), (tx, ty + th / 2)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" '
           f'height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}">',
           '<defs>',
           '<marker id="arrow" markerWidth="9" markerHeight="9" refX="8" '
           'refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#222"/></marker>',
           '<marker id="bar" markerWidth="9" markerHeight="9" refX="4" '
           'refY="3" orient="auto"><path d="M4,0 L4,6" stroke="#222" '
           'stroke-width="1.6"/></marker>',
           '</defs>',
           '<rect width="100%" height="100%" fill="white"/>']
    for e in valid:
        (x1, y1), (x2, y2) = edge_points(e)
        marker = {"arrow": ' marker-end="url(#arrow)"',
                  "bar": ' marker-end="url(#bar)"'}.get(e["head"], "")
        out.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" '
                   f'y2="{y2:.0f}" stroke="#222" stroke-width="1.4"{marker}/>')
        if e["label"]:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            out.append(f'<text x="{mx:.0f}" y="{my - 5:.0f}" '
                       f'text-anchor="middle" font-size="11" fill="#333">'
                       f'{esc(e["label"])}</text>')
    for nid, n in nodes.items():
        x, y, w, h = box(nid)
        out.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" '
                   f'height="{h:.0f}" rx="6" fill="#eef3fa" stroke="#33507a" '
                   f'stroke-width="1.2"/>')
        out.append(f'<text x="{x + w / 2:.0f}" y="{y + h / 2 + 4:.0f}" '
                   f'text-anchor="middle" font-size="12" fill="#123">'
                   f'{esc(n["label"])}</text>')
    out.append("</svg>")
    return "\n".join(out), layers


def main(argv):
    if len(argv) < 3 or argv[1] not in ("check", "layout"):
        print(__doc__)
        return 2
    cmd, path = argv[1], argv[2]
    nodes, edges = load(path)
    if cmd == "check":
        limit = 40.0
        if "--label-max-dist" in argv:
            limit = float(argv[argv.index("--label-max-dist") + 1])
        report = check(nodes, edges, limit)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    if len(argv) < 4:
        print("layout needs an output .svg path")
        return 2
    svg, layers = layout_svg(nodes, edges, vertical="--vertical" in argv)
    with open(argv[3], "w", encoding="utf-8") as f:
        f.write(svg)
    print(json.dumps({"wrote": argv[3],
                      "layers": layers,
                      "orientation": "vertical" if "--vertical" in argv
                      else "horizontal"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
