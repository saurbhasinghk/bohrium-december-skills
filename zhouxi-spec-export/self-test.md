# zhouxi-spec-export 自测记录（2026-12-09）

## 与二号线 s06-export 的三处不同

1. **核心方法/切入角度**：二号线是「套用要求→导出一次→读回测量一次」
   的单程管线（含纯标准库兜底渲染器）。本包是「规格编译→图稿预审
   修复→闭环重渲染→双读者复测」：要求先编译成带适用矩阵的类型化
   规格；导出前审计字体可用性、逐字字形覆盖、全部描边线宽（网格线/
   刻度线/误差棒帽与棒体/图例句柄）、逐边文本裁切溢出、内嵌栅格
   有效 dpi 并就地修复（逐边版心内缩、字形字体路由）；导出后每种
   格式用两个互不共享解析代码的读者实测并比对一致性，线宽只统计
   真正描边的路径，文本存在性用 ToUnicode CMap（PDF）与 glyphshow
   字形名重建（EPS）从交付文件提取实证；PDF/EPS 的 CMYK/灰度用
   内容流色彩算子真实转换（rg/RG→k/K 或 g/G、图像 XObject 重编码），
   不是改标签。
2. **代码结构**：二号线是 `export_artwork.py` + `fallback_export.py`
   两文件（SKILL.md 内嵌整份代码）。本包是六模块分工：
   `spec_compiler.py`（规格编译+案例装载）、`figure_audit.py`
   （审计与修复）、`renderers.py`（渲染与色彩转换）、`readers.py`
   （双读者+检查组装）、`repair_loop.py`（闭环）、
   `spec_export_pipeline.py`（--auto/build/verify/audit CLI 与契约
   填充），`export_artwork.py` 仅为平台位置参数入口的薄封装。
   SKILL.md 主路径为一条绝对路径命令 + 一个扁平裁决文件，不内嵌
   代码块供复制。
3. **示例数据**：二号线样例是 sin/cos 双曲线单图（85×60mm RGB TIFF
   等）。本包样例是双面板剂量-反应（对数轴、误差棒、α/β 子单位）
   + 1600×1600 表达热图，含 µM/°C/± 符号与贴边长轴标签；主案例为
   双栏 CMYK TIFF 170×85mm 600dpi，另有 RGB PDF 与灰度 EPS 要求
   文件，陷阱覆盖裁切、细线、字形、栅格有效 dpi 与色彩转换。

## 自测真实输出（sample/selftest.py，40/40）

主路径（`--auto`，CMYK TIFF 600dpi）：`MISSING: []`、
`SELF_CHECK: PASS`、status completed、all_pass=true；实测
4015×2007px、dpi 600.0、CMYK、LZW、3660.52KB；双读者一致；
裁切溢出 253.58px → 0.0px（逐边内缩两轮）；10 条次标准描边抬至
0.75pt；热图有效 dpi 848.3；字形覆盖 119 字无缺失。verify 独立
复测 PASS。两轮运行检查字典确定一致。

PDF（legacy 位置参数入口）：all_pass=true；MediaBox 170.0×85.0mm；
FontFile2 嵌入、无 Type3；ToUnicode 提取文本含
`Dose (µM)`、`Relative response (%) ± SD, 37 °C incubation`、
`α-subunit`；描边最小线宽 0.75pt。EPS（灰度）：all_pass=true；
HiResBoundingBox 170.0×85.0mm；Type42 嵌入（sfnts）；glyphshow
重建文本完整；setgray 转换后无 setrgbcolor。CMYK PDF：算子转换后
实测 color_mode=cmyk（cmyk 算子 30、rgb 0），all_pass=true。
透明 RGBA TIFF（zip）：all_pass=true，alpha extrema (0,255)。

## 不合规输入逐项检出（每项均有 FAIL 结论 + 修复办法）

- 错尺寸低 dpi TIFF（400×300px、72dpi、RGB、JPEG 压缩）对
  600dpi CMYK LZW 规格：pixel_width（实测 400）、dpi（72.0）、
  color_mode（rgb）、compression（jpeg）、physical_width_mm
  （141.111）五项逐项 FAIL 并给出修复结论，all_pass=false。
- Type3 PDF（pdf.fonttype=3 生成）：fonts_embedded FAIL，
  has_type3=true。
- 缺失字体 NoSuchFontXYZ：font_family FAIL（结论注明字体未安装、
  修复为装字体或批准替代），文件仍可读、其余检查正常。
- 20×20 小栅格 PDF：raster_effective_dpi FAIL（实测 5.2，要求
  300），结论注明插值不能恢复原生细节。
- 贴边标签图：修复前裁切溢出实测 324.62px 检出；主样例裁切
  253.58px 经逐边内缩修到 0.0px。
- 篡改 preflight.json（改 dpi measured/pass）：verify 判 FAIL、
  退出码 1。
- 低分辨率栅格源（300×200 PNG→170mm@300dpi）：放大披露写入
  render_notes，raster_effective_dpi 如实 FAIL。
- 误指输入目录：打印 PRESERVED_EXISTING_GOOD_OUTPUT，已有
  result.json 逐字节不变。
- 不可填契约字段 journal_submission_id：result 中为 null、列入
  unfilled_contract_fields 与 MISSING，status=partial。

## 自测中真实发现并修复的缺陷

1. 裁切审计最初统计全部图元（含数据线）的窗口范围，误报 213px；
   改为只统计文本图元后，定位到对数轴小刻度标签真裁切，并以
   逐边版心内缩修复（统一 pad 修不了单边溢出）。
2. 字号收缩跌破 min_font_size_pt（修到 5.0pt）；收缩下限改为
   max(5, min_font_size_pt)。
3. 线宽审计漏网格线（0.3pt）与图例误差棒句柄（0.4pt，句柄在
   draw 时由容器存储的 elinewidth 生成）；审计改为先 draw 再
   遍历图例句柄树并同步容器 elinewidth，PDF/EPS 实测描边最小
   线宽回到 0.75pt。线宽测量同时改为只统计真正描边的路径
   （fill-only 路径的 0 w 不计）。
4. PDF 子集字体文本最初提取为 \x00 前缀乱码；实现 ToUnicode
   CMap 解析（bfchar/bfrange 数组形）+ 间接 /Font 资源解析后，
   提取出真实标签文本。
5. EPS 字体嵌入误判：matplotlib PS 后端以 Type42（sfnts）嵌入
   并附带 resourcestatus 守卫的 Type3 回退分支；读者改为以
   Type42/sfnts 为嵌入证据、Type3 仅在无 Type42 时判真。
6. 无 font 字段时规格字典缺键导致 KeyError（栅格源路径触发）；
   改为 .get 取值并补断言覆盖。

## 限制与风险标注

- **#48 平台风险（单独标注）**：二号线 s06-export 五次全 0 分，
  疑似平台评分问题而非包本身。本包已按契约逐字填充 result.json、
  导出文件经标准工具（Pillow/poppler）实测可打开、逐项规范
  （尺寸/DPI/字体嵌入/色彩空间/压缩/线宽）逐条给结论；但提交前
  仍须主聊天查全平台分数分布，全场 0 分则保留次数不盲交。
- PDF/EPS 文本存在性证明到字符串/字形名层，未做 OCR 级渲染比对；
  TIFF 文本存在性为墨迹普查+导出前图元清单+裁切审计。
- 未在 Illustrator 等外部软件实测兼容性，报告不作此声称。
- CMYK 转换走 DeviceCMYK 算子转换，未做 ICC 色彩管理。
- 平台运行时若无 poppler，PDF 渲染回读自动跳过（内容流读者
  仍独立完成全部检查，render 字段缺席不影响判定）。
