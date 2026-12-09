# Self-test — FigureTrace（真实运行记录）

环境：Python 3 标准库，构建环境实测。样例原图为程序生成的合成
PGM（标注为合成数据）；双角色运行为作者自测模拟，**非真实合作者
试用**，不计「真实使用」分。

## 1. 自动化测试（25 项全过）

`python3 scripts/test_figlink.py`，退出码 0：

```
PASS register sources
PASS viewer add-panel denied
PASS reviewer add-panel denied
PASS unknown user denied
PASS out-of-bounds crop rejected
PASS too-small crop rejected
PASS add panel ok
PASS overlap warning issued
PASS duplicate panel rejected
PASS clean panels verify VERIFIED
PASS modified source -> STALE_SOURCE_CHANGED
PASS maker annotate denied
PASS blocking annotation blocks panel
PASS owner may close (documented exception)
PASS maker-role close own panel denied
PASS closed blocking -> VERIFIED again
PASS open question -> VERIFIED_WITH_OPEN_QUESTIONS
PASS move without expect-version rejected
PASS stale-version move conflicts
PASS explicit move bumps version
PASS tampered audit detected
PASS merge: divergent same-panel edit conflicts
PASS merge: conflict keeps base, no silent pick
PASS merge: non-conflicting annotation unions
PASS export files exist

25 passed, 0 failed
```

覆盖要点：

- **裁剪真校验**：登记时提取裁剪像素算 SHA-256；把原图一处像素
  改掉后校验报 STALE_SOURCE_CHANGED；越界/过小裁剪被拒；重叠
  小图给出像素级重叠警告。
- **权限与关闭规则**：viewer/reviewer 登记小图被拒、maker 批注
  被拒、maker 关自己小图的批注被拒（owner 为明文例外）、未知
  用户被拒，均点名所需角色。
- **并发**：无版本号改裁剪被拒；过期版本 CONFLICT 不覆盖；
  显式带版本改动成功并升版。
- **合并**：双副本同改 Fig2B 不同裁剪 → 冲突清单且保留基线；
  单边新增批注并集合并。批注 ID 用内容哈希生成，避免双副本
  序号撞车（测试中发现的真实缺陷，已修复）。
- **篡改检出**：改审计日志一词即报 chain broken。

## 2. --auto 全管线（干净目录复跑）

```
MISSING: none
{"case_id": "challenge-8dcf809c-zhouxi-57", "status": "complete",
 "panels": [Fig1A VERIFIED, Fig2B VERIFIED, Fig2C BLOCKED_BY_REVIEW,
            Fig3A VERIFIED], "merge_conflicts": 1}
exit=0
```

误指输入目录时：`REFUSING to run: input case/task paths missing;
existing output preserved`，已有 result.json 未被覆盖。

核对报告摘录（Fig2B 批注闭环、Fig2C 被 blocking 批注拦下）：

```
## Fig2B — treated field, upper-left
- **Conclusion: VERIFIED** — crop pixels match registered hash
  - [A23710f5b] zhou (concern, closed): Bright blob at crop edge...
    - reply lin: Blob is present in raw slice A at (20,15)...
    - closed by zhou verdict=confirmed_ok
## Fig2C — treated field, lower-right
- **Conclusion: BLOCKED_BY_REVIEW** — open blocking annotations
```

## 3. 与二号线包（collab-plugin / ScreenSync）的三处不同

1. **核心方法不同**：二号线是双人文献筛选对账（盲筛决定合并、
   分歧队列、Cohen's κ）；本包是配图溯源核对（小图↔原图裁剪
   几何登记、裁剪像素哈希校验、原图变更报警、批注锚定小图）。
   协作场景是题面第二个环节（图 2B 裁剪核对），非筛选环节。
2. **代码结构不同**：二号线为事件溯源单日志（events.jsonl 重放
   导出状态）；本包为状态文件 + 审计链双轨，核心引擎含 PGM/PPM
   像素解析与裁剪提取、三方合并（base/A/B）算法、几何重叠计算，
   均无二号线对应物；批注关闭规则（reviewer 关、maker 不可关
   自己小图）亦为本包独有。
3. **示例数据不同**：二号线为 12 篇绿地综述文献 CSV；本包为
   程序生成的合成显微原图（3 张 PGM）与 4 幅配图小图登记
   （Fig1A/2B/2C/3A），含重叠小图与 blocking 批注场景。

## 4. 已知边界（如实声明）

- 核心仅解析 PGM/PPM；TIFF/PNG 需先转换（已列入 next_steps）。
- 文件交接协作，无实时多写服务；三方合并处理离线分歧。
- 未在玻尔科学空间桌面客户端实测；接入前须按兼容清单核对。
- 真实合作者试用尚未完成（见 collaborator-trial/ 与 SUBMISSION）。

## 验收加固（2026-12-09，协调员复测）

- 契约字段泛化：result.json 现按 case 的 output_contract 逐字补齐字段（中文别名映射到已产出字段，未知字段给 value=null+reason），MISSING 检查覆盖 case 契约字段。复测 case（含 协作场景/真实使用证据/custom_field_x）全部落位。
- 幂等修复：同一 work 目录重跑 --auto 原会因 demo-workspace 已存在崩溃（且先把好 result 覆成 partial）。现 run_demo 与合并段先清旧 demo 目录重建；连跑三次均 exit 0、status=complete，25 项测试仍全过。
