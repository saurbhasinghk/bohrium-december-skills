# FigureTrace — 配图溯源与裁剪核对协作插件

玻尔科学空间科研协作插件（Skill 形态）：制图者把每幅稿中小图
登记到共享原图的精确裁剪区域，合作者逐幅核对像素级溯源并挂图
批注，交稿前确认每幅图「截的是原图的哪一块」。

## 依赖与版本

- Python 3.10+（标准库，无第三方依赖）
- 玻尔科学空间桌面客户端：**尚未实测**（构建时未能打开飞书兼容
  清单核对）。接入前须按官方兼容清单核对本地任务入口与接口，
  并在此记录实测客户端版本；核心引擎宿主无关，可按清单要求
  打包为源码 .tgz 或导出插件 ZIP。

## 快速跑通（样例）

```bash
python3 scripts/figlink.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 scripts/test_figlink.py
```

或手动走一遍：

```bash
python3 scripts/figlink.py gen-sample --dir sample
python3 scripts/figlink.py --workspace demo init --owner lin
python3 scripts/figlink.py --workspace demo add-user --as lin --user zhou --role reviewer
python3 scripts/figlink.py --workspace demo add-source --as lin --id sliceA --file sample/raw_slice_A.pgm
python3 scripts/figlink.py --workspace demo add-panel --as lin --panel Fig2B --source sliceA --x 12 --y 8 --w 20 --h 16
python3 scripts/figlink.py --workspace demo verify
python3 scripts/figlink.py --workspace demo export --out-dir demo-out
```

## 材料怎样在成员之间交接

工作区是普通文件夹（state.json + audit.jsonl）：制图者建好登记
后把文件夹发给合作者；合作者批注/关闭后交回；双方各改一份时
用 `merge --base <共同基线> --a <副本A> --b <副本B>` 三方合并，
冲突显式列出待人裁决。结果核对在导出目录：
verification_report.md（逐幅结论+批注）、panel_manifest.csv、
verification.json。

## 复用声明

独立开发，未复用已有作品；协作场景取自题面第二个真实环节
（PERIKLES 配图记录，DOI 10.1111/jmi.13360）。
