# Claim graph

## Edges

| pair | slot | verdict | severity | conclusion |
|---|---|---|---|---|
| P1-01|P2-01 | cycle_retention | superseded_version_pair | version_drift_scored_in_timeline | same_lineage_versions:not_independent_evidence |
| P1-01|Q1-01 | cycle_retention | conflict | major | numeric_conflict:rel_diff=0.366;superseded_side:excluded_from_current_verdict |
| P1-01|Q1-02 | cycle_retention | conflict | major | numeric_conflict:rel_diff=0.451;superseded_side:excluded_from_current_verdict |
| P1-01|R1-01 | cycle_retention | cited_repeat | cited_not_scored | cited_claim:not_independent_evidence |
| P1-02|P2-02 | capacity::discharge capacity per gram of sulfur | superseded_version_pair | version_drift_scored_in_timeline | same_lineage_versions:not_independent_evidence |
| P1-02|Q1-03 | capacity::discharge capacity per gram of sulfur | conflict | major | numeric_conflict:rel_diff=0.390;superseded_side:excluded_from_current_verdict |
| P1-03|P2-03 | shuttle_effect | superseded_version_pair | version_drift_scored_in_timeline | same_lineage_versions:not_independent_evidence |
| P1-03|Q1-05 | shuttle_effect | conflict | major | polarity_flip:absent_vs_present;superseded_side:excluded_from_current_verdict |
| P2-01|Q1-01 | cycle_retention | conflict | moderate | numeric_conflict:rel_diff=0.297 |
| P2-01|Q1-02 | cycle_retention | conflict | major | numeric_conflict:rel_diff=0.392 |
| P2-01|R1-01 | cycle_retention | cited_repeat | cited_not_scored | cited_claim:not_independent_evidence |
| P2-02|Q1-03 | capacity::discharge capacity per gram of sulfur | conflict | moderate | numeric_conflict:rel_diff=0.314 |
| P2-03|Q1-05 | shuttle_effect | partial_conflict | moderate | polarity_softened_or_mixed:reduced_vs_present |
| P2-04|Q1-06 | interface_stability | conflict | major | polarity_flip:stable_vs_unstable |
| P2-04|R1-02 | interface_stability | cited_repeat | cited_not_scored | cited_claim:not_independent_evidence |
| Q1-01|R1-01 | cycle_retention | cited_repeat | cited_not_scored | cited_claim:not_independent_evidence |
| Q1-02|R1-01 | cycle_retention | cited_repeat | cited_not_scored | cited_claim:not_independent_evidence |
| Q1-06|R1-02 | interface_stability | cited_repeat | cited_not_scored | cited_claim:not_independent_evidence |

## Intra-document pairs

- Q1-01|Q1-02 (doc-Q1, cycle_retention): intra_document_conflict — same_document_values:rel_diff=0.135
