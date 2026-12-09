#!/usr/bin/env python3
"""Generate the synthetic solid-state-battery sample corpus.

Synthetic mechanics demo only -- not facts about a real field.
Planted structure (2016-2025, ~140 records):
- halide electrolyte: born 2021, fast rise (nascent/frontier target)
- sulfide electrolyte: grows 2016-2021 then plateaus
- garnet electrolyte: strong early, contracts late
- polymer electrolyte: flat absolute counts; share contracts as
  the corpus grows (absolute/share divergence case)
- dendrite suppression: steady growth (expanding)
- nasicon electrolyte (2016-2020) -> nasicon solid electrolyte
  (2021-2025): planted true rename (shared distinctive token
  "nasicon" + shared co-terms + bridge records)
- garnet electrolyte -> sulfide electrolyte share only the generic
  head noun "electrolyte": planted FAKE rename (must classify as
  succession/parallel, never rename)
- moisture stability: limitation sentences repeated across years
  (open-question / gap candidate)
- substring traps: abstracts mention "function" and "cellular"
  without carrying terms "ion"/"cell"
- one mojibake title (UTF-8 mis-decoded as Latin-1, expressed as
  UTF-8 text) that the encoding repair must fix
"""
import json
import os
import random

random.seed(20261209)
HERE = os.path.dirname(os.path.abspath(__file__))

VENUES = ["Nature Energy", "Joule", "Advanced Materials",
          "ACS Energy Letters", "Solid State Ionics", "Chem Mater"]
AUTHORS = ["Chen Wei", "Tanaka Yuki", "Mueller Anna", "Kim Joon",
           "Garcia Luis", "Wang Fang", "Novak Petr", "Singh Priya"]

records = []
_counter = [0]


def add(year, terms, title_hint, citations, abstract_extra=""):
    _counter[0] += 1
    rid = "S%03d" % _counter[0]
    abstract = ("This work studies %s for solid-state batteries. "
                "The %s route is evaluated for ionic transport and "
                "cycling stability. %s"
                % (title_hint, title_hint, abstract_extra))
    records.append({
        "id": rid,
        "title": "%s: study %s in %d" % (title_hint.capitalize(), rid, year),
        "year": year,
        "authors": random.sample(AUTHORS, 2),
        "venue": random.choice(VENUES),
        "citations": citations,
        "terms": terms,
        "abstract": abstract,
        "date_type": "issue",
    })


def series(term_counts, co_terms, hint, cit_base):
    for year, count in term_counts.items():
        for k in range(count):
            terms = [term_counts_term] + random.sample(co_terms, min(2, len(co_terms)))
            extra = ""
            if term_counts_term in ("sulfide electrolyte", "halide electrolyte") and k == 0:
                extra = ("However, moisture stability remains a challenge: "
                         "the sulfide surface degrades in humid air and no "
                         "reliable moisture barrier has been demonstrated.")
            if k == 1 and year % 3 == 0:
                extra += (" The cell function under stack pressure is "
                          "discussed; cellular degradation pathways are "
                          "reviewed without new ion transport data.")
            add(year, sorted(set(terms)), hint,
                max(0, cit_base + random.randint(-3, 15)), extra)


plan = [
    ("halide electrolyte",
     {2021: 2, 2022: 4, 2023: 6, 2024: 8, 2025: 9},
     ["interface engineering", "ionic conductivity"], "halide electrolyte", 18),
    ("sulfide electrolyte",
     {2016: 3, 2017: 4, 2018: 5, 2019: 6, 2020: 7, 2021: 7, 2022: 7, 2023: 6, 2024: 6, 2025: 6},
     ["interface engineering", "moisture stability"], "sulfide electrolyte", 25),
    ("garnet electrolyte",
     {2016: 6, 2017: 6, 2018: 5, 2019: 5, 2020: 4, 2021: 3, 2022: 2, 2023: 1, 2024: 1, 2025: 1},
     ["interface engineering", "cycling stability"], "garnet electrolyte", 30),
    ("polymer electrolyte",
     {2016: 3, 2017: 3, 2018: 3, 2019: 3, 2020: 3, 2021: 3, 2022: 3, 2023: 3, 2024: 3, 2025: 3},
     ["interface engineering"], "polymer electrolyte", 12),
    ("dendrite suppression",
     {2016: 1, 2017: 2, 2018: 2, 2019: 3, 2020: 4, 2021: 5, 2022: 6, 2023: 7, 2024: 7, 2025: 8},
     ["interface engineering", "cycling stability"], "dendrite suppression", 20),
    ("nasicon electrolyte",
     {2016: 3, 2017: 3, 2018: 2, 2019: 2, 2020: 2},
     ["interface engineering", "ionic conductivity"], "nasicon electrolyte", 14),
    ("nasicon solid electrolyte",
     {2021: 3, 2022: 3, 2023: 3, 2024: 2, 2025: 2},
     ["interface engineering", "ionic conductivity"], "nasicon solid electrolyte", 16),
]
for term_counts_term, counts, co, hint, cit in plan:
    series(counts, co, hint, cit)

# bridge records using both nasicon names (rename evidence)
add(2021, ["nasicon electrolyte", "nasicon solid electrolyte",
           "interface engineering"],
    "nasicon electrolyte revisited as nasicon solid electrolyte", 22,
    "We use nasicon electrolyte and nasicon solid electrolyte "
    "interchangeably for the same framework.")
add(2022, ["nasicon electrolyte", "nasicon solid electrolyte",
           "ionic conductivity"],
    "nasicon solid electrolyte (formerly nasicon electrolyte)", 19)

# mojibake record: UTF-8 bytes of a Chinese title mis-decoded as Latin-1
moji_title = "固态电池电解质研究进展".encode("utf-8").decode("latin-1")
records.append({
    "id": "S900", "title": moji_title, "year": 2024,
    "authors": ["Wang Fang"], "venue": "Solid State Ionics",
    "citations": 5, "terms": ["halide electrolyte"],
    "abstract": "Review of halide electrolyte progress for solid-state batteries.",
    "date_type": "issue",
})

records.sort(key=lambda r: (r["year"], r["id"]))
case = {
    "_note": "Synthetic demo case. journal_submission_id is deliberately "
             "unfillable and must stay null with status partial.",
    "case_id": "SAMPLE-ZHOUXI-TREND-001",
    "output_contract": ["research_question", "trend_analysis",
                        "topic_evolution", "representative_works",
                        "research_gaps", "evidence_matrix",
                        "uncertainty", "journal_submission_id"],
    "research_question": "Synthetic demo: which solid-state battery "
                         "electrolyte topics are nascent, expanding, "
                         "plateauing or contracting, who represents "
                         "each stage, and where are the candidate gaps?",
}
with open(os.path.join(HERE, "records.json"), "w", encoding="utf-8") as f:
    json.dump(records, f, ensure_ascii=False, indent=1)
    f.write("\n")
with open(os.path.join(HERE, "case.json"), "w", encoding="utf-8") as f:
    json.dump(case, f, ensure_ascii=False, indent=1)
    f.write("\n")
with open(os.path.join(HERE, "protocol.md"), "w", encoding="utf-8") as f:
    f.write("# Screening protocol (synthetic)\n\n"
            "Databases: synthetic export. Search date: 2025-12-01. "
            "Query: solid-state battery electrolytes 2016-2025. "
            "Inclusion: peer-reviewed electrolyte studies. "
            "Exclusion: editorials without data.\n")
print("records=%d" % len(records))
