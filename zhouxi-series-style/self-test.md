# Self-test record — zhouxi-series-style (2026-12-09)

## 与二号线同题包（g01-series-style，75.5）的三处不同

1. **核心方法/切入角度**：二号线是「先声明 token 配置 + SVG `<symbol>/<use>` 规范素材 + 正则文本校验」。本包是「像素指纹测量 → ΔE 吸附纠偏 → 闭环复测」：风格指纹（StyleDNA）由像素精确色计数测量得到，每个声明颜色用 CIE76 ΔE 与指纹比对并吸附到最近指纹色，图元缩放与字号按指纹归一化，渲染后重新打开 PNG 做像素级复测（尺寸、非背景占比、主色 ΔE、跨图同色同面积）。一致性靠测量闭环保证，不靠声明配置自洽。
2. **代码结构**：二号线是单个 `verify_series.py` + `style_config.template.json`。本包是模块化包 `serieskit/`（`dna.py` 指纹与 ΔE、`glyphs.py` 图元注册表、`render.py` 锁定渲染器、`audit.py` 像素审计）+ 入口 `pipeline.py`（`--auto` 先写契约齐全的临时完整产物集、`--build` 组装并打印 MISSING 清单），Agent 只填一个扁平文件 `agent_fill.json`。
3. **示例数据**：二号线样例是反应器/传感器/阀门两图。本包样例是 CRISPR 编辑流程三图（sgRNA 设计、转染、测序验证），陷阱集为：figB 的 Cas9 配色漂移 `#81b3c9`（指纹色 `#7fb3c8`）、figC 细胞图元 1.3 倍缩放、figC 测序仪标签 11pt（系列字号 9pt）；Cas9 与 cell 跨图复现，验证跨图同色同面积。

## 真实运行（selftest.py，2026-12-09 实跑）

命令：`python3 selftest.py`（内部依次跑 `--auto`、注入三处陷阱、`--build`、像素复测）。

真实输出要点：

- `--auto`：`AUTO partial set written. ... MISSING: []`，临时完整产物集（含 result.json）当场落盘。
- `--build`：`BUILD done: 3 figures rendered (PNG+SVG), 9 objects, 3 style corrections applied, pixel audit PASS.` / `MISSING: []`
- 三处陷阱全部检出并纠偏（结论 CORRECTED，附原因）：
  - `figB_transfection/cas9: color #81b3c9 snapped to #7fb3c8 (role secondary, dE=0.88)`
  - `figC_validation/cell: glyph scale 1.3 normalized to 1.0`
  - `figC_validation/sequencer: label font 11pt normalized to 9pt`
- 生成图文件（每图 PNG+SVG）：`figA_sgrna_design.png/.svg`、`figB_transfection.png/.svg`、`figC_validation.png/.svg`。
- 像素自检数值（PIL 读回 PNG 实测）：
  - figA：尺寸 1200x800，非背景像素占比 0.0348，主色最大 ΔE 0.00，结论 PASS
  - figB：尺寸 1200x800，非背景像素占比 0.0506，主色最大 ΔE 0.00，结论 PASS
  - figC：尺寸 1200x800，非背景像素占比 0.0664，主色最大 ΔE 0.00，结论 PASS
  - figA 像素精确色计数前列：`#ffffff 0.9778`、`#7fb3c8 0.0069`、`#222222 0.0066`、`#2e6fa7 0.0009`、`#e07a3f 0.0009`——图元平涂色以原色 hex 出现在像素中，指纹色真实落地。
  - 跨图一致性：cas9（figA↔figB）同色同面积 PASS；cell（figB↔figC）同色同面积 PASS。
- 契约核查：`case_id=sample-crispr-series-001` 逐字正确；output_contract 八字段（case_id/status/figure_files/style_config/asset_mapping/verification/summary/limitations）全部齐全；`missing=[]`，build 退出码 0。
- 失败兜底实测：`--build` 指向不存在的 fill 文件时，仍写出 partial 产物集（result.json/style_dna.json/asset_map.json/audit_report.json），`status=partial`，打印 `MISSING: [agent_fill.json unreadable: ...]`，退出码 1。

## 验证中真实发现并修复的问题

1. 首版像素审计用中位切分量化取主色，抗锯齿边缘被混成灰色（#64686a 等），主色 ΔE 误报约 11–14 导致审计 FAIL。修复：改用像素精确色计数（平涂图元保留真实 hex），修复后主色 ΔE 为 0.00 且陷阱仍被 ΔE 吸附正确检出。
2. 首版样本 Cas9 在两图用了不同 color_role，跨图审计正确判 FAIL。修复样本使 Cas9 两图同角色、陷阱只剩预设的配色漂移；审计的跨图同色检查保留为硬门。

## 结论

SELFTEST PASS。风格不一致（配色漂移、图元缩放、字号漂移）三类检查均真实检出并纠偏；图文件真生成；像素自检数值如上；result.json 契约字段齐全、case_id 正确。

## 限制

- 图元为示意级锁定几何（matplotlib patches），不做照片级风格迁移；照片类素材的风格统一不在本包范围，result.json 的 limitations 已如实声明。
- 像素审计核尺寸/空白/色距/跨图同色同面积，不判断美学质量；标签保真靠 expected_labels 逐字比对，未做遮挡检查。
