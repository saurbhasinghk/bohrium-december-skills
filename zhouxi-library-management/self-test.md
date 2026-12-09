# Self-test — zhouxi-library-management (Work-Graph Library Vault)

Sample data is **constructed for this self-test** (not a formal case, not a
prepared answer): `sample/make_sample.py` generates a real on-disk library
(materials-lab handover batch) plus `case.json` with metadata, aliases,
administrative version notes, search questions and an `output_contract`.
All outputs below are real runs of `library_vault.py` / `sample/selftest.py`
(32/32 assertions passed); re-running reproduces them.

## 与二号线 library-management 的三处不同（逐条）

1. **核心方法/切入角度不同**：二号线是「清单规划器」——吃一份 inventory
   JSON，按 项目→类型→状态 分类法与 `{project}_{date}_{slug}_vNN` 命名
   方案生成迁移清单（dry-run，只规划不动文件），重复/版本按清单里的
   哈希分组，隔离清单代替删除。本版是「作品图谱保险库」——组织单位是
   **逻辑作品**而非项目文件夹：先真扫描真实文件字节算 SHA-256、用魔数
   嗅探真实类型，再按标记剥离后的指纹聚成作品，作品内按格式族分
   版本与派生（PDF 是 DOCX 的派生资产、不是版本），版本 DAG 的头按
   **行政注记 > 版本号 > final 标记 > mtime** 的证据序判定（名叫
   final 的文件可以输给行政注记），落位按 `works/<work>/{current,
   history,assets}/` **真复制并逐件复核哈希**；另有二号线没有的
   别名漂移修复、双向孤儿结论（引用缺失/在盘无记录）、从文件本身
   重建倒排索引并回答检索问题。文件名标记只认 token 边界，子串
   陷阱（finalized≠final、年份≠版本、v10>v9 数值序）逐条记录为
   defused traps。
2. **代码结构不同**：二号线是单文件 `scripts/plan_library.py` +
   `templates/scheme.template.json` 配置驱动，输入是一份 inventory
   JSON。本版是三个根目录模块 `vault_scan.py`（扫描/嗅探/哈希/
   乱码修复/标记解析）+ `work_graph.py`（指纹/版本 DAG/别名/孤儿/
   检索）+ `library_vault.py`（CLI：`--auto` 一条命令写齐完整产物
   集并真落位，Agent 只改一个扁平文件 `decisions_flat.json`，
   `build` 重跑打印 MISSING 清单，`verify` 从产物独立复核哈希与
   契约）；管线异常时写契约齐全的 partial 产物集而非静默失败。
3. **示例数据不同**：二号线是 12 条 inventory 记录（论文初稿链、
   smith2024 三副本、raw-data 近重复、README 大小写变体、无哈希
   tif），只测规划输出。本版是 14 个真实文件 + 1 条断链的材料
   实验室交接批次：行政注记推翻最新 mtime 的 final 文件、两个
   渲染 PDF 剥名后落位碰撞、finalized 子串陷阱、2024/2025 年报
   年份陷阱、UTF-8 乱码文件名（以普通 UTF-8 文本表达的 mojibake）、
   元数据引用缺失图与在盘无记录文件双向孤儿、终稿别名漂移、
   已符合保险库布局的文件（幂等）、5 个检索问题（含 1 个结论为
   NO_MATCH）；断言覆盖落位后逐件哈希复核与重复运行幂等。

## Planted situations and concluded handlings

| Situation | Concluded handling (real output) |
|---|---|
| `catalyst_paper_final.md` has newest mtime; admin note says v10 supersedes it | DAG head = `catalyst_paper_v10.md` (`PLACED_CURRENT`, `__v03`); final-named file `PLACED_HISTORY` (`__v02`); edges carry `basis: admin-note` |
| v9 vs v10 | Numeric version order: chain `v9 → final → v10` |
| `batch07_copy.csv` byte-identical to `batch07.csv` | `DUPLICATE_OF:data/batch07.csv` (canonical prefers non-copy/non-backup path) |
| `finalized_batch07.csv` | Own work `finalized-batch07`, `PLACED_CURRENT`; trap recorded `substring:final-inside-word` |
| `annual_report2024/2025` | Distinct works (year kept in fingerprint); the 2025 file already at `works/annual-report2025/current/…` keeps its vault path (idempotence) |
| Mojibake filename `æµ‹è¯•æ•°æ�®_calibration.csv` | Repaired by latin-1→UTF-8 round-trip; vault path `works/测试数据-calibration/current/测试数据-calibration.csv`, verified |
| Two rendered PDFs strip to the same vault name | Collision recorded; second placed as `catalyst-paper__668f2b75.pdf` (hash suffix), both verified — never overwritten |
| Metadata references `figures/fig3_sem.png` (absent) | `MISSING_REFERENCED` in orphan report + `MISSING:` line |
| `field_notes_orphan.txt` has no metadata | Indexed from content, `PLACED_CURRENT`, gap named |
| Broken symlink `broken_link.md` | `HOLD_UNREADABLE` with recovery; counted in `MISSING:` |
| Alias `终稿` → superseded final file | `DRIFTED_TO_SUPERSEDED`, resolved to v10 |
| Q5 "quantum entanglement" | Concluded `NO_MATCH` with searched scope (task materials excluded from the index so the question text cannot match itself) |

## Real run output (clean temp dir, platform layout, absolute paths)

```
MISSING: flagged_records=['broken_link.md', 'figures/fig3_sem.png'] unfilled_contract_fields=[] unanswered_questions=['find files about quantum entanglement']
SELF_CHECK: PASS status=complete_with_holds records=16 works=11 counts={'DUPLICATE_OF': 1, 'HOLD_UNREADABLE': 1, 'TASK_MATERIAL': 2, 'PLACED_CURRENT': 8, 'PLACED_HISTORY': 2, 'PLACED_ASSET': 2} placed_verified=12 virtual=0 problems=[]
VERIFY: PASS problems=[]
SELFTEST: 32/32 passed
```

Summary line from `result.json`: `16 records concluded across 11 works;
placed_verified=12; questions answered=4/5`. All five contract fields
（资料结果/操作证据/失败与恢复/运行状态/不确定性） filled; `case_id`
= `sample-lib-001`. Search answers: Q1/Q2/Q4 → `drafts/catalyst_paper_v10.md`,
Q3 → the mojibake calibration file, Q5 → `NO_MATCH`.

Further checks in `sample/selftest.py`: re-running `--auto` produces a
byte-identical manifest (idempotence); `build` with
`{"alias:校准数据": "data/batch07.csv", "bogus-key": "x"}` applies and
audits the alias fix, audits the bogus key as ignored, and prints the
`MISSING:` list; a missing input directory still yields a
contract-complete `result.json` with the correct `case_id`.

## Defects the self-test caught and fixed

1. Mojibake scoring required runs of ≥2 Latin-1-supplement characters,
   but real mojibake alternates them with C1 controls (æµ‹) — scoring
   now counts suspicious characters individually.
2. Admin-head override let a later-processed edge (final→v9) demote the
   true head (v10→final); the head must now be an admin-edge source
   that is not itself admin-superseded.
3. Duplicate canonical choice was alphabetical, crowning
   `backup/batch07_copy.csv`; canonical now prefers non-copy,
   non-backup, shortest paths.
4. The retrieval index included `case.json`, so questions matched their
   own text; task materials are now excluded from the index.

## Limits (stated, not hidden)

- Work grouping is fingerprint-based (marker-stripped name tokens);
  two genuinely different works with identical stripped names will be
  grouped as one work — the flat-file `current:`/`disposition:`
  decisions exist for exactly that correction, and the grouping basis
  is recorded per work.
- Content similarity beyond exact hash (fuzzy near-duplicates) is not
  auto-judged: same-work different-family files become assets with
  `derived_from` edges, never merged.
- Admin-note parsing covers dict notes and common Chinese/English
  supersedes/current phrasings; unparseable notes remain in the
  operation log for the Agent's flat-file correction.

## v2 conservative defect fixes (2026-12-09; v1 score 69.3333)

Only verifiable defects fixed; no new artifact types, no structure or
decision-vocabulary changes, sample conclusions identical to v1
(16 records / 11 works, same counts, same 4/5 answers, selftest 32/32).

| # | Defect → reproduction evidence | Fix | Re-test |
|---|---|---|---|
| 1 | Misdirected input silently overwrote a good product set: `--auto` pointed at an empty dir rewrote `result.json` to `unknown-case / complete / 0 records` with `SELF_CHECK: PASS` (md5 changed) | Guard in `run_pipeline` (and `write_partial`): zero library records + existing good result (named case, non-empty manifest) → refuse, preserve old bytes, print `guard_refused_overwrite` | Empty-dir and wrong-dir reruns: `result.json` md5 unchanged, exit 1 with guard line |
| 2 | `result.json` written but process exited 1 on any self-check problem (and on partial fallback) | Exit 0 once `result.json` is written; problems stay named in `MISSING:`/`SELF_CHECK:`; only `verify` FAIL and the guard exit non-zero | Placement-failure run exits 0 with `SELF_CHECK: FAIL` naming the record; verify exits 1 |
| 3 | `verify` could not catch tampering: counts=999, a HISTORY→CURRENT conclusion flip, and a moved `works.current` all verified PASS | Cross-checks: counts/placement numbers recomputed from manifest, `manifest.json`/`search_answers.json`/`work_graph.json` compared with embedded copies, ≤1 `PLACED_CURRENT` per work and it must equal `works.current`, edges/answers must reference real records, dispositions must be concluded | 4 tamper variants (counts, conclusion flip, current pointer, placement number) all FAIL with named drift; restored file PASSes |
| 4 | Old-marked DAG head was demoted to `PLACED_HISTORY` after selection, leaving `works.current` pointing at a history file and the work with no `PLACED_CURRENT` (`paper_v2_old.md` repro) | Head selection prefers non-old candidates; old files stay in chain as history; all-old works keep the head current with the marker noted in the reason | `paper_v1` CURRENT, `paper_v2_old` HISTORY, `current=paper_v1.md` |
| 5 | Format family judged by extension only, ignoring sniffed kind: text-bytes `report_v2.pdf` became a rendered asset and v1 stayed current | `family_of_record`: magic-byte kinds override extension family; text bytes override binary-claiming extensions; inventory-only keeps extension family | `report_v2.pdf` (text) → manuscript `PLACED_CURRENT`; sample unchanged (real %PDF/PNG magic) |
| 6 | Inventory merge used bare `endswith`: inventory `a.csv` was silently swallowed by scanned `data/xa.csv` | Suffix match requires a `/` path boundary | Both records retained |
| 7 | Metadata keyed by basename falsely concluded `MISSING_REFERENCED` + double-counted present-but-unrecorded; index enrichment missed the metadata too | Metadata keys resolved onto rel_paths (exact → unique suffix/basename) for graph orphans and index building | Basename-keyed metadata: orphans both empty; A1 adversarial (Chinese basename key) answers correctly |
| 8 | Admin-note parsing used `re.search`: a task.md with two supersedes statements lost the second edge | `finditer` for supersedes and current-vote patterns; current regex also accepts "current version is X"; refs stripped of trailing punctuation | Both admin edges present with `basis: admin-note` |
| 9 | Vault collision suffix applied once: third same-name file re-collided and the dest-exists branch overwrote an earlier placed file; scan-time hash failures placed unverified (`verified=False`) | Suffix loops until the target/dest is genuinely free; missing source hash recomputed at placement time | 4 same-name no-hash files → 4 distinct vault paths, contents intact, all `verified=True` |
| 10 | One failed copy (dest is a directory) raised out of `place_files`, sinking the run into `partial_failure` that overwrote the good result, exit 1 | Per-file `OSError` catch: record concluded with `placement_error`, listed in `failures_and_recovery.placement_failures`, status `complete_with_holds`, other placements proceed | Blocked-dest rerun: 11/12 verified, 1 placement failure named in `MISSING:`/`uncertainty`, exit 0, verify FAIL names it |

Adversarial end-to-end runs (main path, fresh dirs): A1 empty file +
Chinese filenames/metadata/contract + duplicate copy (complete, 4/4
contract incl. 来源定位， alias drift resolved, verify PASS); A2 binary
`.md`, text `.pdf`, case-variant names, 5-deep nesting, long text
(complete, case-insensitive vault paths unique, verify PASS); A3
inventory-only with corrupted rows (plan-only status, duplicate by
provided hash, verify PASS); A4 old-marked middle version + two admin
statements in task.md (chain v1→v2_old→v3, both edges admin-note,
verify PASS). No crashes, no missing `result.json`, no silent data loss.
