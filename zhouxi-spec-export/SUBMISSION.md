# SUBMISSION — 规范导出与文件检查（S06）

## 好任务

本 Skill 面向科研图稿的「按期刊生产规范导出并预检」任务：输入是一个
提供 `make_figure()` 的 matplotlib 作图脚本（或一张已有栅格图）加一份
技术要求 JSON（目标文件名、格式 TIFF/PDF/EPS、物理尺寸、分辨率、颜色
模式、压缩方式、字体、透明度、最小线宽/字号、文件大小上限），期望产出
是按 `file_name` 导出的真实图文件、一份逐项实测的 `preflight.json`
（每项 required/measured/pass，并以 all_pass 汇总），以及符合平台统一
约定的 `result.json`。它明确不处理：新增科学数据分析或重设科研内容、
声称未实测的外部软件兼容性、把改 dpi 标签或插值放大冒充原生高分辨率。
这个任务值得做，因为图稿交付失败大多不是画错了，而是导出环节的尺寸、
分辨率、色彩空间、字体嵌入、线宽、边缘裁切出了问题；把「导出—读回
实测—定位修复—复测」做成可复用管线，能让 AI 在无人盯着的平台测试里
稳定交付可打开、合规范、且报告不说谎的文件。

## 好作品

入口 `SKILL.md` 主路径置顶：一条绝对路径命令
（`spec_export_pipeline.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work`）
跑完整管线，Agent 只编辑一个扁平文件 `review_flat.json` 做裁决，
`build` 应用裁决、`verify` 独立复测。平台的位置参数入口
`export_artwork.py <要求.json> <作图脚本.py> <输出目录>` 由薄封装
兼容。引擎分工：`spec_compiler.py` 把宽松的要求 JSON 编译成类型化
规格（单位归一、字段别名映射、默认值与忽略键逐项留痕、按格式的检查
适用矩阵）；`figure_audit.py` 在导出前审计图稿（字体可用性、逐字字形
覆盖、含网格线/刻度线/误差棒帽/图例句柄的描边线宽、逐边文本裁切
溢出、内嵌栅格有效 dpi）并就地修复；`renderers.py` 负责 TIFF 收尾与
PDF/EPS 渲染及 CMYK/灰度色彩算子转换；`readers.py` 用双读者实测
交付文件（TIFF：Pillow vs 标准库 IFD 解析；PDF：对象/ToUnicode 解析
vs 原始流扫描，另有 poppler 渲染回读；EPS：DSC 解析 vs 算子扫描），
最小线宽只统计真正描边的路径，文本存在性用 ToUnicode/glyphshow
从导出文件里提取比对；`repair_loop.py` 做渲染→实测→诊断→修复→
重渲染的闭环（每轮重载图稿、至多 3 轮、交付最佳轮并原地复测）。
判断规则：每项检查必有结论（通过，或失败+具体修复办法；不适用项
单独列明理由），修不了的失败（缺字体、低分辨率栅格源、EPS 透明度）
如实保留为失败；`result.json` 含 case_id 与全部契约字段，未填字段
为 null 并列入清单、状态降为 partial；误指输入目录时不覆盖已有
完整产物；result.json 写出即退出 0，仅 verify 失败非零。复用到新
案例只需换输入文件：规格编译吸收字段别名与单位差异，审计与双读者
不依赖具体图稿内容。

## 好效果

用自备合成样例真实验证（剂量-反应双面板+热图，含 0.4pt 误差棒、
0.3pt 网格、µ/α/β/°/± 符号、贴边长轴标签、内嵌栅格热图）：
CMYK TIFF（170×85mm、600dpi、LZW、Liberation Sans）实测
4015×2007px、dpi 600、CMYK、LZW、3.7MB，all_pass=true；审计发现
253.6px 文本裁切（对数轴小刻度标签）并以逐边版心内缩修到 0.0px；
热图有效 dpi 实测 848。PDF（RGB）与 EPS（灰度）均 all_pass=true，
字体为嵌入 TrueType/Type42，文本存在性由 ToUnicode/glyphshow
提取实证，描边最小线宽实测 0.75pt；CMYK PDF 经算子转换后实测
DeviceCMYK 并通过。40 条断言的自测套件还证明：错尺寸 72dpi RGB
JPEG TIFF 的像素/dpi/颜色模式/压缩/物理尺寸五项逐项检出并给出
修复结论；Type3 PDF 的字体嵌入失败检出；缺失字体如实判失败且文件
仍可读；20×20 小栅格有效 dpi 5.2 检出；贴边标签裁切在修复前检出
（324.6px）；篡改 preflight 后 verify 判 FAIL 并非零退出；低分辨率
栅格源的放大被披露且有效 dpi 如实判失败；误指输入目录时已有产物
逐字节保留；两轮运行检查结果确定一致。仍会失败或有限制的情况：
所需字体未安装时只能如实判失败（需装字体或批准替代）；EPS 无法
携带透明度；栅格源分辨率不足时插值不能恢复原生细节；PDF/EPS 的
文本存在性证明到字符串层，未做 OCR 级字形渲染比对；未在
Illustrator 等外部软件中实测，不作此类声称。以上均为实际运行
结果，未编造基准分数。
