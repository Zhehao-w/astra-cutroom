# 审片、局部修改与可迁移工程

Phase 3 的主循环是确认方向、编排、预览、观察和听审、修改、复查、交付。操作由 Astra 执行，用户可以只描述希望改变和保持的内容。命令示例从仓库根目录执行。源文件、工程和导出目录分开存放。所有 JSON 使用 UTF-8。

## 从已有状态接手

先执行 `python scripts/cutroom.py -p "../工程" status --verify`。有 needs_rescan 时先重定位。核对 damaged_deliveries 中的损坏交付物，以及 timeline_requirements 中目标清单缺少的素材、LUT 和需外部提供的人像中间片。检查 stage、active 及用户最新反馈。workflow.next 建议下一步，changes、reviews、deliveries 分别保留最近一条记录，可能属于历史版本，核对 render_id 和 timeline 后再采用。渲染文件位于工程 .cutroom/outputs。不要用旧方案的批准替代新方案的确认。

- 没有确认时按[前期流程](commands.md)展示方案。只授权试剪时，保持试剪清单绑定和范围限制。
- 已确认时按[时间线手册](timeline.md)制作。render 返回 render_id 与 timeline 摘要。ID 可用唯一前缀。恢复时通过 status.renders 找到 spec.timeline。
- 渲染中断后检查原件和最新反馈，再用 produce 加清单摘要重做该任务。历史输出不会被覆盖。
- 方向变化回到 propose。内容层面的局部调整保留原确认，由下述流程核对范围。

## 1. 审阅真正生成的文件

```text
python scripts/cutroom.py -p "../工程" screen 渲染ID
python scripts/cutroom.py -p "../工程" screen 渲染ID --at 1.5 --at 2.0
```

screen 核对文件和清单摘要，对输出全长解码。检测持续至少 80 毫秒的近黑、持续至少 0.4 秒且低于 −50 dB 的静音、音量峰值、音轨缺失与时长偏差。对声音较小、刻意留黑、强反差转场等场景逐条判断，不自动删改。有普通视频图层时，freezedetect 会将持续至少 1 秒、与普通视频区间重叠至少 1 秒的近静止画面列入 freezes，附候选镜头 ID 与起止时间。照片和显式定格本身不触发此提示。叠层遮挡和静态机位可能产生误报，缺少滤镜时按提示手动核对。时长检查无法证明口型同步。自动检测不能判定笑点、语义、字幕缺字或主次声音是否清楚。

默认同时抽查首尾、中点和剪点前后。--at 只收窄画面取样范围，全长技术检查仍运行。打开返回的 file 观看连续镜头、对白与字幕，查看 evidence 指向的 .cutroom/looks 子目录内 audit.json 及 PNG。带音轨时 listen.wav 提供 24 kHz 双声道听审副本，细节回到实际视频。复查配乐和对白的遮蔽、重音与动作、镜头重复、衔接和停顿。不能听审时明确记录尚未核验，不替真实作品伪造 pass。

## 2. 记录结论并优化

```json
{
  "picture": "第一个镜头的构图可保留，答案却在提问时已经出现。",
  "sound": "0.5 秒处和弦与对白竞争。",
  "pacing": "揭晓太早，片尾留白过长。",
  "warnings": "色差来自刻意切换背景，保留。",
  "findings": [
    {"at": 0.3, "issue": "答案先于第二句出现", "action": "移至第二句起点"}
  ]
}
```

```text
python scripts/cutroom.py -p "../工程" verdict 渲染ID revise "../工程/意见.json"
```

另一个结论是 pass。画面、节奏为必填，有声音时写 sound，有告警时说明 warnings。revise 至少需要一个带时间的问题。pass 时 findings 可省略。每次重跑 screen 之后需重新记录结论。结论属于 Astra 的审片判断，不代替用户的方向确认。

在已授权范围内针对问题修正、重新渲染和复看。相同问题连续两轮没有改善时保留最佳可用版本，说明取舍并询问是否换方向。涉及用户明确保留项或创作方向改变时先确认。通过的预览交用户看，未收到反馈时不要虚构反馈。

## 3. 只修改指定对象

```text
python scripts/cutroom.py -p "../工程" locate 渲染ID --at 4.2
python scripts/cutroom.py -p "../工程" locate 渲染ID --query "回头"
python scripts/cutroom.py -p "../工程" timeline 原清单摘要
python scripts/cutroom.py -p "../工程" revise 渲染ID "../工程/修订.json" --allow middle --feedback "中间缩短两秒，后半段选镜不变"
python scripts/cutroom.py -p "../工程" produce 新清单摘要
```

locate 按成片时间找所有覆盖该时刻的图层和声音，或匹配镜头 ID、标题和相关素材笔记。查询是字面匹配。Astra 将自然语言和章节意图映射到具体 ID。取回原清单，另存完整候选，明确可改 ID。多个对象重复 --allow。新添或删除也需列出相应 ID。

revise 比较真实基线和候选清单。未授权对象的定义与相对顺序必须保留，允许因相对锚点整体顺延。全局设置变更不走局部修改。查看 diff.changed、moved、frame_delta 与 review_ranges。检查固定字幕整个显示区间的画面交集。即使首帧未变，尾端跨到下一镜也要复看。发现跨镜、关键帧联动、图层顺序变化时核实意图。saved=false 表示尚未保存，修正后重试或用 --resolution 写明已解决的取舍。不可用该选项越过受保护对象的限制。若须改动保护范围，先获得用户同意。

saved=true 后使用返回的 timeline 调用 produce。该命令复用已保存清单并再次检查授权和原件。复看受影响区和前后衔接，必要时全片复查。独立的 render 是完整清单入口，不执行局部保护比较。处理局部反馈必须使用 revise 流程。

## 4. 正式交付与打包

```text
python scripts/cutroom.py -p "../工程" produce 已审定的清单摘要 --final
python scripts/cutroom.py -p "../工程" screen 正式渲染ID
python scripts/cutroom.py -p "../工程" verdict 正式渲染ID pass "../工程/正式审片.json"
python scripts/cutroom.py -p "../工程" deliver 正式渲染ID
python scripts/cutroom.py -p "../工程" pack "../归档副本"
```

正式质量版本已经通过审片时可直接沿用。deliver 仅登记当前方案已审的正式文件，返回路径与 SHA-256，不会外发。预览、旧审片、被替换文件或未确认版本均不可登记。交付说明包括视频路径、修改摘要、保留项、审片结论与限制。

同一方案存在更新的已保存修订时，先按 workflow.pending_timeline 制作、复查对应版本。交付的清单与最新修订不一致时，deliver 默认拒绝。只有明确选择了另一个版本时才用 `deliver 渲染ID --historical`，记录中的 historical_against 指向当时最新修订。仍须有同一方案、同一文件的有效正式审片记录。不要用此选项跳过用户指定的修改。

pack 将当前候选原片按内容去重复制，包括未选入成片的候选与参考。仅在用户需要打包时使用。目标必须是尚不存在的独立目录。许可不允许复制时传 --exclude 文件，格式为完整素材或 LUT 摘要到重新获取说明的 JSON 对象。先核对使用权。不要把带有私人原片的包当作可公开发布的成片。

包内 manifest.json 记录初始内容哈希、缺失与排除清单。media 保存源素材，隐藏的 .cutroom 保存活动状态、历史清单和反馈、引用的 LUT 与登记交付的正式文件。无预览、检测缓存、抽帧或模型。历史已移除素材不随当前集合打包。archive_complete 表示打包范围内没有缺件或排除项。有外部人像依赖时，即使归档范围完整，complete 仍为 false。portrait_dependencies 按清单列出绑定摘要，须另行保管对应私有目录，重做时逐个加 --portrait。complete=false 时说明依赖或缺件，不能声称可完整重现。移动整个目录后直接使用新目录作为 -p 参数，先 status --verify，再用清单摘要重渲染。重审已打包视频须重新 screen。复现效果还依赖本地可用字体、滤镜和版本。
