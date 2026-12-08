---
name: relation-diagram-arrow-fix
description: Correct arrows and re-layout relationship/flow/mechanism diagrams without changing scientific meaning — inventory every arrow's source, target and claimed relation against the caption/text and the given correct-relation list, fix reversed directions, wrong endpoints, dangling arrows and detached labels, then re-arrange nodes for the target orientation (horizontal/vertical) with minimal crossings, and verify by re-reading the corrected diagram arrow by arrow. Use when a relation diagram's arrows are wrong, tangled, or must be re-typeset in a new layout.
---

# Relation Diagram Arrow Correction & Re-layout — 关系图箭头校正与版面重排

## Runtime contract (read this first)

Inputs: `/input/case.json`, `/input/task.md`, and the figure files
they reference under `/input/` (original diagram image, node/relation
list, correct arrow directions and meanings, target layout
requirements, allowed-change scope). Outputs: `/app/output/`.
Work: `/app/work/`. Budget: 64 requests / 900 s.

Step 0: `ls -R /input`, read task.md and case.json. Extract
`case_id`, the figure file(s), the node list, the **correct
relation list** (source → target, direction, meaning per arrow),
the target layout (orientation, size, reading order), the
allowed-change scope, and `output_contract` fields. Write a
provisional `/app/output/result.json` (case_id + all contract
fields, status "in_progress") immediately, then refine it.

Deliverables: the corrected figure file, a rendered preview of it
(the figure itself at readable size, or an SVG/PNG render when the
diagram was rebuilt vectorially), a before/after change ledger, and
`/app/output/result.json` finalized last. Report honest
status/uncertainties in result.json; never fabricate a check you
did not run.

## Core idea

A relation diagram makes claims with its arrows. Correcting it is
therefore two separate jobs that must not be mixed: **semantics**
(is each arrow's direction, endpoints and label what the input
says?) and **geometry** (is the layout readable?). Semantics is
fixed by evidence — the given correct-relation list and the
caption/text — never by what looks tidy. Geometry may change
freely (positions, routes, spacing) as long as every semantic
claim survives intact.

## Workflow

1. **Arrow semantics inventory** (`/app/work/inventory.json` or a
   table in your notes). One row per arrow in the original figure:
   arrow id, source node, target node, arrowhead style, label text,
   claimed relation (activates / inhibits / binds / flows to / …),
   and the evidence for that claim — the input's correct-relation
   list entry, caption sentence, or body-text statement. Also list
   every node (id, label) and every relation in the input list that
   has **no** arrow yet. This inventory is the ground truth for all
   later steps; build it before touching the figure.

2. **Defect scan.** Compare the inventory against the input's
   correct relations and classify each discrepancy:
   - **Reversed direction** — arrowhead at the wrong end relative
     to the stated relation.
   - **Wrong endpoint** — arrow lands on a node the relation does
     not name (including landing on a label or mid-line of another
     arrow).
   - **Dangling arrow** — one end attached to nothing, or to a
     node not in the node list.
   - **Missing / extra arrow** — a listed relation has no arrow,
     or an arrow claims a relation the input never states.
   - **Crossing clutter** — arrows cross so often, or run so
     parallel-close, that endpoints are ambiguous.
   - **Label detachment** — an edge label sits closer to a
     different arrow (or to no arrow) than to its own.
   - **Inconsistent arrowheads** — the same relation drawn with
     different heads (arrow vs bar vs none), or different
     relations drawn identically where the input distinguishes
     them (e.g. activation ▲ vs inhibition ⊣).
   - **Node defects** — missing, duplicated, or mislabeled nodes;
     labels clipped or occluded by arrows.
   When the diagram is available (or transcribable) as JSON —
   nodes with boxes, edges with endpoints/direction/labels — run
   the bundled checker for the structural subset:
   `python3 diagram_check.py check <diagram.json>` reports dangling
   endpoints, duplicate edges, reversed pairs, detached labels,
   crossing count, mixed arrowheads and isolated nodes. For raster
   inputs, transcribe the inventory into that JSON form first; the
   checker then audits your transcription, and the transcription
   doubles as the re-layout spec in step 4.

3. **Meaning-preservation gate (before any edit).** For each
   defect, decide the correction from evidence, in this priority:
   (a) the input's correct-relation list; (b) the caption;
   (c) the body text / task description; (d) nothing — then do
   not "fix" it. Rules:
   - Never flip an arrow on aesthetics alone. A direction change
     requires textual evidence (a–c); without it, keep the arrow
     as drawn and flag it in the ledger as "direction unverified —
     author confirmation needed".
   - Never delete a node, label or relation to make room. Space
     problems are solved by layout (step 4), not by content loss.
   - Never invent a relation the input does not state, and never
     upgrade a vague connector ("associated with") into a causal
     arrow.
   - If input sources conflict (list says A→B, caption says B→A),
     follow the correct-relation list, record the conflict in the
     ledger and in result.json uncertainties.
   - Arrowhead meaning is part of semantics: if the input uses
     bar heads for inhibition, corrected arrows keep bar heads.

4. **Re-layout.** Arrange nodes for the target layout:
   - Reading order first: sources upstream, sinks downstream,
     following the dominant flow direction (left→right for
     horizontal, top→bottom for vertical targets). Layer nodes by
     longest path from sources; feedback arrows route around the
     outside rather than forcing the layout to fold.
   - Minimize crossings: order nodes within each layer so
     connected nodes sit near each other (barycenter ordering);
     reroute long arrows around node blocks instead of through
     them. Some crossings are topologically forced (e.g. complete
     bipartite connections) — accept the minimum, and make each
     remaining crossing unambiguous (no arrowhead or label at the
     crossing point).
   - Label proximity: every edge label sits next to its own line,
     closer to it than to any other line; node labels centered in
     their boxes, never clipped.
   - Consistent spacing: uniform gaps within a layer, aligned
     node edges, one font size per label role, arrowheads one
     size per meaning.
   - Orientation change (horizontal ↔ vertical) re-derives
     positions from the layering; it never rotates text sideways
     or mirrors the diagram (mirroring would reverse left/right
     semantics such as before/after panels).
   Vector route: `python3 diagram_check.py layout <diagram.json>
   <out.svg> [--vertical]` emits a layered SVG (boxes, arrowheads,
   labels) with endpoints/directions copied unchanged. Raster
   route: call the image model with the original figure plus an
   explicit per-arrow correction list from the inventory ("arrow
   e3: move head from node X to node Y, direction X→Y, label
   'phosphorylates' stays with this arrow; nodes A–E keep labels
   …; layout: vertical, reading top→bottom") — vague instructions
   like "fix the arrows" are not acceptable.

5. **Before/after change ledger** (`change_ledger.md` in work
   dir, summarized in result.json). One row per change: arrow/node
   id, defect class, before state, after state, evidence cited
   (relation-list entry / caption quote), and changes explicitly
   NOT made (flagged-but-kept arrows, with reason). The ledger is
   how a reviewer audits that meaning was preserved.

6. **Verification by re-reading.** Read the corrected diagram as
   a stranger would, arrow by arrow, and check against the
   inventory and caption:
   - every listed relation present exactly once, correct source,
     target, direction, head style, label;
   - no extra arrows, no missing nodes, every label legible and
     attached to its own element;
   - crossing count and label distances re-measured (rerun
     `diagram_check.py check` on the corrected JSON transcription;
     target: zero errors, crossings at the achievable minimum);
   - target layout met (orientation, reading order, margins).
   Any failure goes back to step 4 (geometry) or step 3
   (semantics) — never paper over it in the report. If the image
   model repeatedly corrupts an arrow, deliver the best achievable
   figure, rebuild that arrow vectorially if possible, and state
   the limitation honestly in result.json.

## Hard rules

- The input's correct-relation list outranks the original
  drawing; the original drawing outranks your aesthetic sense.
  Direction changes need textual evidence, else flag for author.
- Content is never deleted for space. If the target canvas is too
  small, expand margins / shrink whitespace / reduce font to the
  legibility floor — in that order — and report any remaining
  squeeze.
- One arrow, one meaning: arrowhead style, label and direction
  travel together through every edit; moving an arrow without its
  label (or vice versa) is a defect, not a shortcut.
- Deliver actually generated files (corrected figure + preview),
  never a description of what the figure "would" look like.
- Honest status: unverified directions, source conflicts and
  model limitations go in the ledger and result.json
  uncertainties — a flagged uncertainty beats a confident error.

## Bundled resources

- `diagram_check.py` — structural checker (dangling endpoints,
  duplicates, reversed pairs, detached labels, crossings, mixed
  arrowheads, isolated nodes) and layered SVG re-layout
  (horizontal/vertical) over a JSON diagram description.
- `self-test.md` — recorded runs: a clean signaling diagram
  (zero findings) and a broken diagram where every planted defect
  class is caught; re-layout outputs verified as valid SVG.
- `sample/` — the two sample diagrams and their re-layout SVGs.
