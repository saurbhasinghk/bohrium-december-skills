---
name: zhouxi-local-edit
description: Mask-first pixel surgery for local figure edits with hash-chain version protection. Each round's authority is a binary mask — pixels inside may change (recolor, texture, label, shape, asset swap), pixels outside are composited from the hash-pinned parent version unchanged and re-verified on the saved files (outside-mask drift must be 0 px). Versions are content-addressed by SHA-256 so multi-round edits inherit exactly the designated base and any version can be rolled back by hash. Use for local modifications and continuous multi-round revision of scientific figures.
---

# zhouxi-local-edit — 掩膜优先像素手术 · 哈希链版本保护

## 主路径（原样运行，一条命令跑完）

```bash
python3 /skills/weekly-skill/scripts/run.py --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work --auto
```

`--auto` 依次执行：发现输入 → 先写契约齐全的临时完整产物集（`result.json` 含 `case_id` 与全部 `output_contract` 字段、`edited.png` 暂为底图副本，状态 honest partial）→ 逐轮执行（哈希钉父版 → 建掩膜 → 像素手术 → 合成 → 落盘复测）→ 组装对照图/修改记录/版本链 → 自检打印 `MISSING:` 清单。`result.json` 成功写出且校验全过时 exit 0；仅像素校验 FAIL 时 exit 1；输入目录无有效案例/图且已有完整结果时拒绝覆盖（exit 2，不动旧产物）。

输入契约：`/input/case.json` 含 `case_id`、`base_image`、`output_contract`、`rounds[]`（每轮：`round_id`、`base_version`、`kind`∈recolor/texture/label/shape/asset、`bbox`[x0,y0,x1,y1]、`from_color`/`to_color`/`label_text`/`shape`/`asset`、`target`、`description`）；图文件在 `/input/`。案例为自由文本时，Agent 只填一个扁平文件 `/app/work/agent_fill.json`（键 `round1_kind`、`round1_bbox`、`round1_base_version`、`round1_to_color`…），其余全部脚本派生，填完重跑同一命令。

输出（`/app/output/`）：`edited.png`（最终图）、`comparison.png`（BEFORE/AFTER/改动像素红标三联图）、`figure_v0..vN.png`（每版图）、`edit_record.md`（逐轮记录）、`version_chain.json`（哈希链）、`result.json`（`case_id` + 全部契约字段 + 逐轮结论）。每轮与每项检查都有 pass/fail 结论，无待定桶。

## 方法：掩膜即授权，哈希即版本

1. **掩膜优先（maskforge.py）**：每轮先建二值掩膜——换色/材质轮用颜色簇掩膜（bbox 内与源色距离≤70 的像素，膨胀 1px 含抗锯齿边缘，绝不越出 bbox）；标签/形状/素材轮用矩形掩膜。掩膜文件落盘（`mask_<round>.png`）可审计。保护不是「小心别碰」，而是合成公式 `out = where(mask, edited, parent)`：掩膜外像素按构造逐像素等于父版。
2. **像素手术（pixelops.py）**：recolor 按原亮度调制目标色（保明暗层次、落点为指定色相）；texture 在簇内叠条纹/点阵纹理；label 以边框中位色清底后居中重绘文字；shape 清底重绘圆/三角/方/菱形；asset 把替换素材缩放贴入 bbox。全部真改像素，不出提示词冒充成品。
3. **落盘复测（run.py verify_pair）**：每轮保存后重新读文件逐像素比对——掩膜内改动像素 >0（目标真改了）、掩膜外改动像素 =0（保护区逐像素不变）、记录平均绝对差。任一不满足该轮结论 fail、总状态 partial，不静默放行。`--verify-only --before --after --mask` 可独立复检任意前后对。
4. **哈希链版本（chain.py）**：每版按 SHA-256 内容寻址存入版本仓，链条目记父版 id 与父版哈希；开轮前重算父版哈希，不符即拒绝在漂移底图上施工。每轮底图以案例 `base_version` 指定为准（可继承上一轮，也可分支回更早版本），绝不按「最新文件」猜。回退 = 按哈希恢复任意版并验证恢复字节哈希一致，管线每跑自动做 v0 回退证明。

## 硬规则

- 一轮一掩膜：掩膜外像素改动数必须为 0，1 个像素漂移即该轮 fail（自测篡改 1px 被拦截）。
- 底图只认指定版本+哈希：父版哈希对不上就停轮报错，不拿近似版本顶替。
- 已确认修改靠链继承：分支轮（如底图=v1 而非 v2）必须保留 v1 的修改且不含 v2 的修改，像素级可证（自测 r3）。
- 不捏造原图不存在的实验细节；标签只改案例指定的文字，形状/颜色只落案例指定的值。
- 误指输入目录（无有效 case/图）时拒绝覆盖已有完整产物并报错；超长/失败仍留契约齐全的 honest partial，不交空包。

## 文件分工

- `scripts/maskforge.py` 掩膜构建（矩形/颜色簇/膨胀）；`scripts/pixelops.py` 五种像素手术；`scripts/chain.py` 内容寻址版本链与回退；`scripts/run.py` 编排（--auto/--verify-only、临时产物集、MISSING 自检、防覆盖）；`scripts/make_sample.py` 生成自测样本（2×2 荧光复合图+三轮案例）。
- `sample/case.json`、`sample/task.md` 自测案例（图由 make_sample.py 生成）；`self-test.md` 真实运行与像素核查数字；`SUBMISSION.md` 提交说明。

## 复用到新案例

新案例按输入契约写 `case.json`（图放 `/input/`，轮次给 bbox 与目标值），跑主路径命令即可；bbox 拿不准时先看 `comparison.png` 的红标区校准后改 `agent_fill.json` 重跑，版本链会自动重建。位图为原生路径；SVG 输入需先由运行环境栅格化为 PNG 再进入同一管线（无栅格化工具时管线给 honest partial 并具名原因）。
