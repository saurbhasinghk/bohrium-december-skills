# Self-test — 文献数据清洗与标准化 (zhouxi-biblio-cleaning)

Sample: `sample/records.csv` — a synthetic 20-record clinical extraction
batch (Chinese column headers, three extraction tools) with planted
defects. All outputs below are real runs of `clean_ledger.py` /
`sample/selftest.py`; re-running reproduces them byte-identically.

## 与二号线 biblio-cleaning 的三处不同（逐条）

1. **核心方法/切入角度不同**：二号线是「编号规则库（R-FLD…R-DD 优先级带）
   + 待确认清单（pending list）」，冲突与模糊对只排队等人裁决。本版是
   「指纹聚类 + 单位代数 + 结论台账」：论文身份由 DOI/标题 shingle/
   作者/年份多证据指纹聚类决定；单位不查整串表、而是解析成量纲向量
   组合换算（未见过的复合单位也能换，跨量纲构造性拒绝，质量↔物质的量
   浓度只在摩尔质量已知时桥接，HbA1c 走仿射关系）；每条记录当场得出
   唯一结论（KEEP / KEEP_WITH_FLAGS / MERGED / QUARANTINE），冲突当场
   按证据层级指定 primary 并保留 alternate，**没有待定桶**；守恒式
   输入 = 保留 + 合并 + 隔离由脚本机器校验。条件指纹做数值归一
   （pH 7 ≡ pH=7.0），二号线自述其条件键在此情形下会欠合并。
2. **代码结构不同**：二号线是单文件 `scripts/biblio_clean.py`
   （profile/clean 两模式）+ 外部 `rules.biblio.json` 配置。本版是三个
   根目录模块 `unit_algebra.py` / `fingerprint.py` / `clean_ledger.py`
   （--auto/build/verify），词表内嵌代码、组织方表与 Agent 修正统一走
   一个扁平文件 `overrides_flat.json`（含保留键 `__vocab__`），build
   重跑并打印 MISSING 清单；另有独立 verify 从产物复核守恒。
3. **示例数据不同**：二号线是光催化领域 14 条（TiO2/ZnO 降解率、pH
   条件、µg/L 换算）。本版是临床领域 20 条（糖尿病/高血压 RCT 结局：
   HbA1c %↔mmol/mol 仿射换算、血糖 mg/dL↔mmol/L 摩尔质量桥、血压
   kPa↔mmHg、比例↔百分比），植入缺陷含二号线没有的「年份冒充」
   （五位年份 20241、样本量 n=2020 冒充年份）与胰岛素笔 clicks/day
   未知单位。

## Planted defects

| Record | Planted defect | Concluded handling |
|---|---|---|
| C02 | Same extraction as C01 from ToolB: DOI `https://doi.org/10.2337/DC23-0001`, HbA1c 55.2 mmol/mol vs 7.2 %, authors "Wei Wang; Li Chen" | Affine conversion 7.2 % → 55.1915 mmol/mol; **MERGED into C01** |
| C03 | Same paper/indicator, metformin 2000 mg/day arm (HbA1c 6.9 %) | Different condition fingerprint → **kept separate** (different experiment) |
| C04 | Same arm as C01 but HbA1c 7.6 % in text p.5 vs 7.2 % Table 2 | **Conflict CG1 concluded**: primary C01 (table > text), C04 alternate preserved |
| C06 | Glucose 7.0 mmol/L vs C05's 126 mg/dL; journal full name vs abbreviation | Molar-mass bridge 126 mg/dL → 6.99394 mmol/L; **MERGED into C05** |
| C07 | Interval SBP `128-135` mmHg; author mojibake `GarcÃ­a` | Stays interval; author repaired to Garcia |
| C08 | SBP 17.1 kPa, valsartan arm | 17.1 kPa → 128.26 mmHg; separate substance/arm, kept |
| C09 | Year `20241` (5 digits); title mojibake `Î²-cell` | `year_suspect_digits`, year null; title repaired to β-cell |
| C10 | DOI `10.2337` (no suffix); year `n=2020` (sample size); glucose 101 mg/dL | DOI invalid flagged, not invented; `year_suspect_sample_size`; clusters with C09 by title+author, 101 mg/dL → 5.606 mmol/L ≈ 5.6 → **MERGED into C09** |
| C11 | Insulin dose unit `clicks/day` (unknown atom) | Conversion refused, value 38 untouched, `unknown_unit` |
| C12/C13 | Adverse-event rate 0.12 proportion vs 12 % | Ratio conversion; **C13 MERGED into C12** |
| C14 | Censored LDL `<0.5` mmol/L | Bound + direction kept, value empty |
| C15 | BMI `27.4 ± 3.1` kg/m2 | Split value/uncertainty; unit canonicalised kg/m² |
| C16 | Value `未报告`, year `NR` | Missing stays missing, `missing_value` |
| C17 | DOI-less re-extraction of Paper G2, identical title/author/year | Fingerprint cluster (title+author+year edge); **MERGED into C05** |
| C18 | Value `approx. ninety` | **QUARANTINE** (value_unparseable), retained in ledger |
| C19 | Glucose `1,250` µg/mL | Separator parse + bridge → 6.93843 mmol/L |
| C20 | Clean record | KEEP, no flags |

## Real run output (clean directory, platform layout)

Skill copied to a fresh directory, invoked by absolute path from `/`:

```
MISSING: flagged_records=['C01', 'C02', 'C04', 'C09', 'C11', 'C16', 'C18'] unfilled_contract_fields=['原始实验原始数据']
SELF_CHECK: PASS status=complete counts={'input_records': 20, 'keep': 9, 'keep_with_flags': 5, 'merged': 5, 'quarantine': 1, 'conservation_ok': True, 'output_records': 14, 'conflict_groups': 1, 'paper_clusters': 9}
VERIFY: PASS
```

Conservation: **20 = 9 KEEP + 5 KEEP_WITH_FLAGS + 5 MERGED + 1 QUARANTINE**.
Cleaned table 14 rows; analysis table 13 rows (conflict alternate C04
excluded there, preserved in cleaned table + ledger). Lineage: 77 entries,
each with transform name, before/after, formula where applicable, source
paper and location.

Spot checks from the cleaned table:

- C01: value `55.1915 mmol/mol`, verdict KEEP_WITH_FLAGS (`value_conflict`,
  role primary); C04: `59.563 mmol/mol`, role alternate. CG1 primary basis:
  evidence hierarchy table > figure > text > abstract.
- C05: `6.99394 mmol/L` (formula `126 mg/dL / 180.156 g/mol = 6.99394 mmol/L`
  in lineage); C19: `6.93843 mmol/L` from `1,250 µg/mL`.
- C08: `128.261 mmHg` from 17.1 kPa. C07 interval `128-135 mmHg` preserved.
- Defects before: invalid_doi 1, unknown_unit 1, missing_cells 3,
  mojibake_suspect 3, unparsed_value 1, censored_values 1, year_suspect 2.
  After: mojibake 0 in titles, unparsed 0 outside quarantine (C18 isolated
  with reason), invalid_doi/unknown_unit remain 1 each **by design**
  (preserved + flagged, not invented away).
- Unmapped vocabularies reported for table growth: journals
  [Atherosclerosis], substances [atorvastatin, semaglutide], units
  [clicks/day]; indicators all mapped.
- Kept-separate evidence: cluster P01 / hba1c / metformin spans condition
  fingerprints `1000 24 metformin mg/day wk` and `2000 24 metformin mg/day wk`.
- Contract: `case_id=sample-zhouxi-biblio-01`, all 19 contract fields
  present as keys; `原始实验原始数据` honestly null with `unfilled_note`
  (the materials contain extraction records, not raw experimental data).

## Self-test suite

`python3 sample/selftest.py` → **47 passed, 0 failed**, covering: unit
algebra (glucose bridge, HbA1c affine, proportion→%, unseen compound
`mg·m^-2·d^-1`, unknown-unit refusal, cross-dimension refusal,
bridge-missing no-guess), conservation, all five merges, dose-arm
separation, concluded conflict primary, DOI invalid/canonicalised, both
year-impersonation forms, mojibake repairs, author-variant unification,
interval/censored/± handling, unknown-unit untouched, missing never
filled, quarantine, separator+bridge, flat-file overrides (conflict
primary flip CG1→C04, verdict override with audit, conservation holds),
platform-layout run (absolute path, foreign cwd, MISSING + SELF_CHECK
PASS), contract keys + honest null, byte-identical rerun, verify PASS
and verify catching a tampered count.

## Bugs found and fixed during testing

1. **Eager dict evaluation**: building the numeric-operands dict literal
   evaluated `parsed["lo"]` for scalar records → KeyError. Fixed with
   kind-branched operand selection.
2. **Compound unit without target**: `mg·m^-2·d^-1` parsed but had no
   canonical target (`no_target`). Fixed by composing a canonical target
   from the dimension vector, so any parsed compound lands somewhere
   principled.
3. **Conflict role overreach**: duplicates inside the primary's equality
   bucket were labelled `alternate`, which would have blocked their
   merge. Fixed: role `primary_duplicate` merges normally; only
   other-bucket records are alternates.
4. **Contract fuzzy-fill too eager**: a single shared CJK bigram （数据）
   filled the unfillable field `原始实验原始数据` with the cleaned table.
   Fixed: fuzzy fill now requires ≥2 shared tokens or one long latin
   word; the field is honestly null.
5. **Canonical unit spelling**: `kg/m2` canonicalised to `kg/m^2`;
   superscript display (kg/m²) now used for exponents 2/3/−1/−2/−3.

## Known limits (stated, not hidden)

- DOI validation is syntactic; a well-formed but unregistered DOI passes.
- Title-cluster threshold 0.85 with surname+year gates is conservative:
  a re-extraction with a heavily rewritten title will stay a separate
  cluster (visible in `cluster_edges` absence), never wrongly merged.
- Molar-mass bridge covers listed analytes only; an unlisted analyte
  stays in mass concentration (mg/L) rather than guessing a bridge.
- HbA1c affine relation applies to levels; change-from-baseline values
  in % would need delta conversion (×10.929) — the indicator table does
  not distinguish level vs change, so such batches should add a distinct
  indicator synonym via `__vocab__`.
- Mojibake repair covers UTF-8-misread-as-cp1252/latin-1; GBK misreads
  are counted and left for humans.
