#!/usr/bin/env python3
"""Signal inventory for AI-feature editorial triage.

Scans a UTF-8 manuscript text and reports candidate AI-feature
signals with line anchors: hedge stacking, generic-transition
density, list parallelism, vague attribution, emphasis markers,
and comparisons / degree rankings split by whether the sentence
carries a numeric or citation baseline.

This is INVENTORY SUPPORT ONLY. A signal count is not a verdict:
whether any flagged expression is an editorial problem depends
on its contextual function and on whether a concrete defect
exists in context. That judgment is made by the triage
procedure in SKILL.md (three tests), never by this script.

Usage:
    python3 inventory_signals.py manuscript.txt [--json]

Exit code: 0 = scan completed; 2 = input unreadable.
Stdlib only.
"""

import json
import re
import sys

# ---------------------------------------------------------------- lexicons

HEDGES = [
    "可能", "或许", "也许", "大概", "一定程度上", "某种程度上",
    "相对", "较为", "似乎", "倾向于", "有望", "或可",
    "may", "might", "perhaps", "possibly", "relatively",
    "somewhat", "tend to", "tends to", "likely",
]

TRANSITIONS = [
    "此外", "另外", "与此同时", "综上所述", "总的来说", "总而言之",
    "另一方面", "不仅如此", "换言之", "也就是说", "由此可见",
    "in addition", "furthermore", "moreover", "in conclusion",
    "overall", "on the other hand", "in other words",
]

EMPHASIS = [
    "值得注意的是", "值得一提的是", "需要强调的是", "特别强调",
    "至关重要", "不可或缺", "尤为重要", "不容忽视",
    "it is worth noting", "notably", "crucial", "vital",
    "plays a crucial role", "plays an important role",
]

VAGUE_ATTRIBUTION = [
    "研究表明", "有研究指出", "有研究表明", "研究显示",
    "众所周知", "普遍认为", "学界认为", "已有研究",
    "studies show", "research shows", "it is well known",
    "previous studies", "it has been shown",
]

SCAFFOLDS = ["首先", "其次", "再次", "最后", "一是", "二是", "三是",
             "firstly", "secondly", "thirdly", "finally"]

COMPARISON_MARKERS = [
    "相比", "相较", "优于", "高于", "低于", "大于", "小于",
    "超过", "不及", "明显", "显著", "更为", "更加",
    "最高", "最低", "最大", "最小", "最好", "最优", "最差",
    "compared with", "compared to", "higher than", "lower than",
    "greater than", "significantly", "more than",
]
# "比…高/低/多/少" comparative constructions the marker list misses.
COMPARATIVE_RE = re.compile(r"比[^，。；]{0,16}(?:高|低|多|少|大|小|强|弱)")

# A sentence "has a baseline" if it carries a number or a citation.
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|倍|个|例|株|g|kg|mg|mm|cm|m|ha|°C|℃)?")
CITATION_RE = re.compile(
    r"\[\d+(?:[-,，]\d+)*\]|（[^）]*(?:19|20)\d{2}[^）]*）"
    r"|\([^)]*(?:19|20)\d{2}[^)]*\)|图\s*\d|表\s*\d|Fig\.\s*\d|Table\s*\d",
    re.IGNORECASE,
)
ENUM_RE = re.compile(r"（\d+）|\(\d+\)|^\s*\d+[.、)]", re.MULTILINE)
SENT_SPLIT_RE = re.compile(r"(?<=[。！？；.!?;])\s*")


# ---------------------------------------------------------------- helpers

def split_sentences(lines):
    """Yield (line_no, sentence) pairs; line_no is 1-based."""
    for idx, raw in enumerate(lines, start=1):
        text = raw.strip()
        if not text:
            continue
        for sent in SENT_SPLIT_RE.split(text):
            sent = sent.strip()
            if sent:
                yield idx, sent


def find_markers(sentence, lexicon):
    low = sentence.lower()
    return [m for m in lexicon if m.lower() in low]


def has_baseline(sentence):
    return bool(NUMBER_RE.search(sentence) or CITATION_RE.search(sentence))


# ---------------------------------------------------------------- scan

def scan(text):
    lines = text.splitlines()
    sentences = list(split_sentences(lines))
    total_chars = sum(len(l.strip()) for l in lines if l.strip())

    hedge_stacking = []
    transitions = []
    emphasis = []
    vague = []
    comparisons_with = []
    comparisons_without = []
    scaffolds = []

    for line_no, sent in sentences:
        hedges = find_markers(sent, HEDGES)
        if len(hedges) >= 2:
            hedge_stacking.append(
                {"line": line_no, "markers": hedges, "sentence": sent})

        tr = find_markers(sent, TRANSITIONS)
        if tr:
            transitions.append(
                {"line": line_no, "markers": tr, "sentence": sent})

        em = find_markers(sent, EMPHASIS)
        if em:
            emphasis.append(
                {"line": line_no, "markers": em, "sentence": sent})

        va = find_markers(sent, VAGUE_ATTRIBUTION)
        if va and not CITATION_RE.search(sent):
            vague.append(
                {"line": line_no, "markers": va, "sentence": sent})

        sc = find_markers(sent, SCAFFOLDS)
        if sc:
            scaffolds.append(
                {"line": line_no, "markers": sc, "sentence": sent})

        cm = find_markers(sent, COMPARISON_MARKERS)
        if COMPARATIVE_RE.search(sent):
            cm = cm + ["比…高/低（比较结构）"]
        if cm:
            entry = {"line": line_no, "markers": cm, "sentence": sent}
            if has_baseline(sent):
                comparisons_with.append(entry)
            else:
                comparisons_without.append(entry)

    # List parallelism: enumeration markers and 、-triplets per line.
    enumerations = []
    triplets = []
    for idx, raw in enumerate(lines, start=1):
        text = raw.strip()
        if not text:
            continue
        if ENUM_RE.search(text):
            enumerations.append({"line": idx, "text": text})
        # three or more 、-joined items inside one sentence
        for sent in SENT_SPLIT_RE.split(text):
            if sent.count("、") >= 2:
                triplets.append({"line": idx, "sentence": sent.strip()})

    transition_count = sum(len(t["markers"]) for t in transitions)
    density = round(transition_count * 1000 / total_chars, 2) if total_chars else 0.0

    return {
        "notice": (
            "INVENTORY ONLY — signal counts are not verdicts. "
            "Whether a flagged expression is an editorial problem "
            "is decided by the contextual triage tests in SKILL.md."
        ),
        "total_chars": total_chars,
        "sentence_count": len(sentences),
        "hedge_stacking": hedge_stacking,
        "generic_transitions": {
            "count": transition_count,
            "per_1000_chars": density,
            "hits": transitions,
        },
        "emphasis_markers": emphasis,
        "vague_attribution_no_citation": vague,
        "comparisons_with_baseline": comparisons_with,
        "comparisons_without_baseline": comparisons_without,
        "list_parallelism": {
            "enumerations": enumerations,
            "scaffolds": scaffolds,
            "triplets": triplets,
        },
    }


def render_text(report):
    out = []
    out.append("=" * 64)
    out.append("AI-FEATURE SIGNAL INVENTORY (support only — not a verdict)")
    out.append("=" * 64)
    out.append(report["notice"])
    out.append(f"characters: {report['total_chars']}   "
               f"sentences: {report['sentence_count']}")
    out.append("")

    def section(title, hits, fmt):
        out.append(f"-- {title}: {len(hits)}")
        for h in hits:
            out.append("   " + fmt(h))
        out.append("")

    section("hedge stacking (sentences with >=2 hedge markers)",
            report["hedge_stacking"],
            lambda h: f"L{h['line']} {h['markers']} :: {h['sentence']}")

    gt = report["generic_transitions"]
    out.append(f"-- generic transitions: {gt['count']} markers, "
               f"{gt['per_1000_chars']} per 1000 chars")
    for h in gt["hits"]:
        out.append(f"   L{h['line']} {h['markers']} :: {h['sentence']}")
    out.append("")

    section("emphasis markers", report["emphasis_markers"],
            lambda h: f"L{h['line']} {h['markers']} :: {h['sentence']}")

    section("vague attribution (no citation in sentence)",
            report["vague_attribution_no_citation"],
            lambda h: f"L{h['line']} {h['markers']} :: {h['sentence']}")

    section("comparisons WITH numeric/citation baseline",
            report["comparisons_with_baseline"],
            lambda h: f"L{h['line']} {h['markers']} :: {h['sentence']}")

    section("comparisons WITHOUT baseline in sentence",
            report["comparisons_without_baseline"],
            lambda h: f"L{h['line']} {h['markers']} :: {h['sentence']}")

    lp = report["list_parallelism"]
    out.append("-- list parallelism")
    out.append(f"   enumerations: {len(lp['enumerations'])}")
    for h in lp["enumerations"]:
        out.append(f"   L{h['line']} :: {h['text']}")
    out.append(f"   scaffolds （首先/其次/最后…): {len(lp['scaffolds'])}")
    for h in lp["scaffolds"]:
        out.append(f"   L{h['line']} {h['markers']} :: {h['sentence']}")
    out.append(f"   、-triplets: {len(lp['triplets'])}")
    for h in lp["triplets"]:
        out.append(f"   L{h['line']} :: {h['sentence']}")
    out.append("")
    out.append("Reminder: presence of a signal does not make an "
               "expression an editorial problem, and absence does "
               "not clear one. Judge function and defect in context.")
    return "\n".join(out)


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    as_json = "--json" in argv
    if not args:
        print("usage: inventory_signals.py <text-file> [--json]",
              file=sys.stderr)
        return 2
    try:
        with open(args[0], "r", encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: cannot read {args[0]}: {exc}", file=sys.stderr)
        return 2
    report = scan(text)
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
