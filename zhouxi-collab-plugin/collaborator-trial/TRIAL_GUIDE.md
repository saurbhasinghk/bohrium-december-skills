# 给合作者的试用说明（FigureTrace 真实协作记录取得路径）

题面「真实使用与科研收益」40 分要求：至少一位实际合作者用插件
完成自己那一步，并留下可核对的批注、修订记录或共同产物。本文件
是给那位合作者（审稿方）的一页说明。合作者无需报名、无需到场。

## 你要做的事（约 20–40 分钟）

你是一篇待投稿稿件的合作者。制图者已经把稿中每幅小图登记到
FigureTrace 工作区（小图 ↔ 原图 + 裁剪位置）。你需要逐幅核对：
这幅小图是否真的截自登记的原图区域？有疑问就直接批注在小图上。

```bash
# 0) 解压参赛包（需要 Python 3.10+，无其他依赖）
cd zhouxi-collab-plugin

# 1) 一键校验全部小图（逐幅给出结论）
python3 scripts/figlink.py --workspace <工作区路径> verify

# 2) 有疑问的小图：批注挂在小图上（severity: question/concern/blocking）
python3 scripts/figlink.py --workspace <工作区路径> annotate --as <你的名字> \
  --panel Fig2B --severity concern --text "亮斑在原图里吗？"

# 3) 制图者回复后，你确认无误则关闭（制图者不能替你关）
python3 scripts/figlink.py --workspace <工作区路径> close --as <你的名字> \
  --annotation <批注ID> --verdict confirmed_ok

# 4) 导出核对报告，把工作区 + 报告交回制图者
python3 scripts/figlink.py --workspace <工作区路径> export --out-dir <导出目录>
```

若校验报 STALE_SOURCE_CHANGED，说明原图在登记后被改过——请在
记录里写明，并让制图者重新登记后再核对。

## 请填这张记录（脱敏后随包提交）

复制 `trial-record.template.md` 填好：你核对了几幅图、用时多少、
发现几个问题（几幅原图已变、几幅裁剪对不上、几幅批注待答）、
与以往发截图问位置相比省了什么或多了什么负担。批评和「不好用」
同样有价值——请照实写。回传方式：把填好的记录 + 导出的
verification_report.md + panel_manifest.csv 发给制图者（参赛者），
由参赛者脱敏后随参赛包提交。
