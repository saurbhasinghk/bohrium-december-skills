# Self-test — relation-diagram-arrow-fix

All outputs below are real runs of the bundled `diagram_check.py`
(stdlib only) on the samples in `sample/`, executed 2026-12-08.
Samples are synthetic JSON diagrams authored for this test; no
platform case material was used.

## Sample 1 — clean diagram (`sample/good-diagram.json`)

A five-node signaling diagram: Ligand → Receptor → {Kinase,
Transcription factor} → Target gene, all labels placed next to
their own arrows.

Command: `python3 diagram_check.py check sample/good-diagram.json`

```json
{
  "nodes": 5,
  "edges": 5,
  "valid_edges": 5,
  "crossing_count": 0,
  "errors": [],
  "warnings": [],
  "ok": true
}
```

Exit code 0. A correct diagram produces zero findings — the
checker does not invent defects.

## Sample 2 — broken diagram (`sample/broken-diagram.json`)

Five nodes, six edges with planted defects: one arrow pointing at
a nonexistent node (`GHOST`), a reversed pair (P→Q and Q→P), a
label placed 153px from its line, one crossing pair (e1×e2), mixed
arrowhead styles (arrow + bar), and an isolated node
(`ORPHAN`).

Command: `python3 diagram_check.py check sample/broken-diagram.json`

```json
{
  "nodes": 5,
  "edges": 6,
  "valid_edges": 5,
  "crossing_count": 1,
  "errors": [
    {
      "type": "dangling_endpoint",
      "edge": "e5",
      "detail": "edge e5 endpoint(s) ['to'] reference missing node(s): ['GHOST']"
    }
  ],
  "warnings": [
    {
      "type": "reversed_pair",
      "edge": "e3",
      "detail": "edges e3 (P -> Q) and e4 (Q -> P) form a reversed pair; verify against the caption/text that both directions are intended before keeping either"
    },
    {
      "type": "detached_label",
      "edge": "e6",
      "detail": "edge e6 label 'phosphorylates (detached label)' is 153px from its line (limit 40px); readers may attach it to the wrong arrow"
    },
    {
      "type": "edge_crossings",
      "count": 1,
      "detail": "1 crossing pair(s): e1xe2; consider re-layout (reorder nodes, reroute) without changing endpoints or direction"
    },
    {
      "type": "mixed_arrowheads",
      "detail": "arrowhead styles in use: arrow (e1, e3, e4, e6); bar (e2); confirm each style encodes a distinct meaning (e.g. arrow=activates, bar=inhibits) and is used consistently for that meaning"
    },
    {
      "type": "isolated_node",
      "node": "ORPHAN",
      "detail": "node ORPHAN ('Orphan factor') has no edges; either a missing arrow or a node that should not be in the diagram — do not delete without author confirmation"
    }
  ],
  "ok": false
}
```

Exit code 1. Every planted defect class is caught and named with
the edge/node id involved. Note the checker **flags** the reversed
pair and the isolated node for evidence-based review instead of
auto-fixing them — matching the SKILL's meaning-preservation gate
(a reversed pair can be genuine feedback; an isolated node must
not be silently deleted).

## Re-layout (`layout` mode)

```
$ python3 diagram_check.py layout sample/good-diagram.json sample/good-relayout.svg
{"wrote": "sample/good-relayout.svg", "layers": [["LIG"], ["REC"], ["KIN", "TF"], ["GENE"]], "orientation": "horizontal"}

$ python3 diagram_check.py layout sample/good-diagram.json sample/good-relayout-vertical.svg --vertical
{"wrote": "sample/good-relayout-vertical.svg", "layers": [["LIG"], ["REC"], ["KIN", "TF"], ["GENE"]], "orientation": "vertical"}

$ python3 diagram_check.py layout sample/broken-diagram.json sample/broken-relayout.svg
{"wrote": "sample/broken-relayout.svg", "layers": [["R", "ORPHAN"], ["P"], ["Q", "S"]], "orientation": "horizontal"}
```

Layering follows the flow (Ligand → Receptor → {Kinase, TF} →
Target gene) in both orientations; the broken sample's P↔Q cycle
is layered deterministically instead of hanging. All three SVGs
parse as valid XML with 5 node boxes + background, 5 arrows and
10 text elements (5 node labels + 5 edge labels) — verified with
`xml.etree`. The dangling edge e5 (→ GHOST) is excluded from the
drawing rather than rendered to a phantom node.

## Known limitations (observed, not hypothetical)

- The checker works on a JSON transcription of the diagram. For
  raster inputs, transcription errors are the operator's
  responsibility; the SKILL mitigates this by making the
  transcription double as the auditable inventory.
- Crossing reduction uses one barycenter sweep; topologically
  forced crossings (e.g. the e1×e2 pair in the broken sample,
  a K2,2 pattern) cannot be removed by node ordering alone and
  need edge rerouting in the final rendering step.
- The checker cannot judge whether a direction is scientifically
  correct — by design. Direction verdicts come from the input's
  relation list and caption, per the SKILL's evidence gate.
