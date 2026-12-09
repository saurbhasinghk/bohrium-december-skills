# zhouxi-local-edit 自测记录（2026-12-09 真实运行）

## 与二号线 g03-local-edit 的三处不同

1. **核心方法/切入角度不同**：二号线是 SVG 元素级路线——按 `data-object` 定位元素、改属性、校验非目标元素逐字节不变，版本靠台账表。本包是掩膜优先的像素手术路线——授权单位是二值掩膜文件，合成公式 `out = where(mask, edited, parent)` 使保护按构造逐像素成立，再落盘复测；版本靠 SHA-256 内容寻址哈希链（父版哈希钉死、回退按哈希恢复并验字节），而非台账登记。
2. **代码结构不同**：二号线为单个 `verify_edit.py` 校验器 + 台账模板，编辑动作由 Agent 手工完成。本包为四模块管线：`maskforge.py`（掩膜构建）、`pixelops.py`（五种像素手术真改图）、`chain.py`（版本链/回退）、`run.py`（编排、临时产物集、MISSING 自检、防覆盖、--verify-only），编辑与核查全由脚本执行。
3. **示例数据不同**：二号线样本为反应器+传感器 SVG 两轮（换色→改半径）。本包样本为 800×600 的 2×2 荧光显微复合图（A 灰散点对照 / B 蓝色菌落簇 / C 绿色细胞+比例尺标签 / D 橙色三角标记），三轮含分支：r1 菌落换色、r2 比例尺标签 50→20 um、r3 从 v1 分支改标记形状（须保 r1、须排除 r2）。

## 自测运行（干净目录，主路径参数结构一致）

```
python3 scripts/make_sample.py /tmp/zle-test/input
python3 scripts/run.py --case /tmp/zle-test/input/case.json --task /tmp/zle-test/input/task.md --input-dir /tmp/zle-test/input --out /tmp/zle-test/output --work /tmp/zle-test/work --auto
→ MISSING: none
→ status=complete all_pass=True rounds=3 final=v3 changed_vs_base=16510px   (exit 0)
```

## 像素核查数字（落盘文件逐像素复测）

| 轮 | 底图 | 掩膜 px | 掩膜内改动 px | 掩膜外改动 px | 平均绝对差 | 结论 |
|---|---|---|---|---|---|---|
| r1 recolor B 菌落 #2456c8→#e07a3f | v0 | 15604 | 15604 | 0 | 109.082 | pass |
| r2 label C 比例尺 50→20 um | v1 | 2820 | 787 | 0 | 44.592 | pass |
| r3 shape D 三角→圆（分支） | v1 | 4096 | 906 | 0 | 25.732 | pass |

版本链：v0 sha256 `0711aae17aa77a1d...` → v1 `660044fcd143...` → v2 `f83bd8be05f9...`；v3（分支自 v1）`84ddd376a4b3...`，其 parent_sha256 与 v1 一致。v0 回退证明 pass（恢复字节哈希一致）。最终图 vs 底图总改动 16510 px。

分支继承像素证明（独立脚本复算）：
- v3 vs v1 在标签框内改动 = 0 px（r2 被正确排除）；v2 vs v1 同框 = 787 px（r2 确实生效于 v2）
- v3 vs v1 在 B 面板改动 = 0 px（r1 换色被完整继承）；v3 vs v0 在 B 面板 = 15604 px（r1 修改在最终图真实存在）
- v3 vs v1 全图 = 906 px（只有 r3 形状改动）

篡改拦截：把 v1 在掩膜外改 1 个像素后 `--verify-only` → changed_outside_px=1、conclusion=fail、exit 1。

防覆盖：以空输入目录对已有完整 output 重跑 → REFUSE_OVERWRITE、exit 2，旧 result.json 状态保持 complete 未被动过。

视觉核查：comparison.png 三联图（BEFORE/AFTER/红标改动区）人工看图确认——B 面板蓝色菌落变橙、D 面板高亮三角变圆、A/C 面板与最终分支预期一致（C 标签在 v3 保持 50 um，系分支排除 r2 的正确结果）。

## 限制

- 掩膜由 bbox（+颜色簇）定义，目标定位精度取决于案例/agent_fill 给的 bbox；bbox 偏了改动区就偏，但掩膜外零漂移保证不随 bbox 质量变化，红标对照图可校准后重跑。
- 换色为亮度调制色相替换，复杂材质照片的真实感融合（光影/纹理连续性）不在程序化核查内；texture 轮为图案叠加，非生成式材质。
- SVG 输入需运行环境有栅格化工具转 PNG 后进入管线；纯 SVG 元素级编辑不在本包路径内。
- 标签重绘用 DejaVu 字体，特殊字体/上标排版需 Agent 在 agent_fill 阶段确认可接受。
