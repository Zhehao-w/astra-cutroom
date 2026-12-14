# 时间线与本地渲染

视频剪辑可用 portrait 绑定[全分辨率精修中间片](video-retouch.md)，仅在指定片段替换画面。运动、画面修复、抠像、混音与同步见[视听手册](effects.md)。

工程目录中保存 UTF-8 JSON 文件。下面是格式示例。替换版本、完整素材 ID 与时点，并核准原片长度。时间均为秒。输出是一支 SDR 视频，横竖均可。示例的 3 秒主镜头在第 2.5 秒开始与下一镜重叠。

```json
{
  "revision": 1,
  "width": 1280,
  "height": 720,
  "fps": "30000/1001",
  "beats": [0.5, 1.5, 2.5],
  "clips": [
    {"id":"open","asset":"视频完整ID","start":0,"in":1,"duration":3,"gain":0.7},
    {"id":"detail","asset":"图片完整ID","start":{"clip":"open","edge":"end","offset":-0.5},"duration":2,"zoom":1.12,"fade_in":0.5},
    {"id":"music","asset":"音频完整ID","start":0,"duration":4.5,"gain":0.22,"fade_out":0.4},
    {"id":"caption","text":"先听一听","start":{"clip":"open","source":1.3},"duration":1.2},
    {"id":"title","text":"再靠近一点","start":{"beat":2},"duration":1,"y":0.35,"size":0.08}
  ]
}
```

## 操作

命令均从仓库根目录执行，替换示例路径。先读 status --verify。validate 检查编排、轨道边界和文字尺寸。文字测量会调用本机 FFmpeg，轨道时长不明时可能读取原件的包时间戳。仍须单独核准授权和实际输出。

```text
python scripts/cutroom.py -p "../工程" validate "../工程/剪辑.json"
python scripts/cutroom.py -p "../工程" render "../工程/剪辑.json"
python scripts/cutroom.py -p "../工程" render "../工程/剪辑.json" --final
python scripts/cutroom.py -p "../工程" timeline 完整清单摘要
```

- trial_only 只允许指定清单的预览。若用户只同意试剪某一段，Astra 先将清单限定在那一段，核对语义范围和时长，再按 [许可记录](commands.md) 保存其摘要。程序校验清单一致性，不能理解自然语言授权。修改试剪清单需重新确认。
- approved 可输出当前方案的预览或成片。重提方案后不得沿用旧许可。旧项目缺少清单绑定的试剪许可不能直接渲染。
- 每次输出写到工程 .cutroom/outputs 下的独立 MP4，保留历史文件。临时文件在解码校验、帧数、音轨、色彩标记和原件检查通过后才发布。失败详情见 status 的 renders，取回 spec.timeline 对应清单后可重试。
- 预览最长边 960，正式版本按目标尺寸。共用同一编排，先完整合成再缩放。这样便于保持构图，复杂工程预览仍可能较慢。当前不做增量编码。

## 时间规则

- revision 指活动提案。宽高用正偶数，fps 可填整数或分数，分数使用字符串。beats 为按时间严格递增的节拍位置，Astra 根据听审提供。下标从 0 开始。
- id 唯一。duration 指输出时长。start 可以是绝对秒数、相对镜头 start/end 的偏移、镜头源时刻 source 或节拍 beat。offset 可负。先在有理数时间上求解，再分别量化到画面帧与 48 kHz 采样点。区间含起点，不含终点。
- 源时刻必须落在引用片段内。变速后计算为镜头开始时间加 (source − in) / speed。找不到、被裁掉或循环引用的锚点必须修正。若锁定标题落在画面外，validate 返回警告，需判断是否有意留黑。
- 输出长度取最晚结束点，包括音乐和标题。检查未覆盖的区间，可能出现黑场。前后镜头相接用前镜的 end；叠化让新层提前进入并设置 fade_in。后写的画面在上，所有文字层在最上方。

## 时间与字幕预检

- in 从文件的播放起点计时。视频晚于音频开始时，保留前导间隔，露出下层画面或黑底。查看 picture_first 和 video_gap。字幕、提示音和选段仍按共同时间线定位。改用精修中间片时，由工具把源时间换为画轨时间，勿手动再减一次。
- 容器总时长可能长于画轨。完全无画面的取段、超过画轨末尾一个输出帧容差的取段都会失败。需要尾音时将音频单独铺在下一镜下，需要延长末帧时明确使用 freeze。音轨仅覆盖部分区间时检查静音提示。旧工程首次校验可能重读轨道信息。
- 标题按实际字体、字号、显式分行、位置和描边测量。validate 的 title overflow 给出 ID、时点和像素尺寸，render 与 produce 会阻止越界输出。优先按语义分行、拆成两条或调位置，重新校验。仍需在实际视频中核对缺字、遮脸、对比度及平台安全区。
- 锚点允许正向与反向引用。解析按依赖关系进行，图层顺序仍以原清单为准。循环或失效引用会给出校验错误。

## 调色扩展

可在顶层使用 asset_grades、scene_grades 和 grade，在镜头内使用 scene 和 grade。详见 [调色手册](grading.md)。新调色层在透明度合成之前执行，旧版镜头的 brightness、contrast、saturation 仍在其后执行，避免叠加重复校正。render 返回 render_id，可交给 color-check。试剪摘要覆盖全部调色参数，外部 LUT 使用内容摘要锁定。

## 可用字段与限制

| 对象 | 字段与规则 |
| --- | --- |
| 取景 | 默认完整显示。可用 [picture.cover](effects.md) 铺满片段框，指定静态裁切位置或随播放时间移动 |
| 视频与音频 | asset 为完整 SHA-256。in 默认 0，speed 在 0.25–4 之间。原片须覆盖 duration × speed。stream 可选 video、audio 或 both，默认使用可用音画，取首条相应轨道 |
| 定格 | 视频使用 freeze 为 true，在 in 处冻结画面并静音。若要延续声音，单独铺 audio 轨 |
| 构图 | box 使用归一化的左、上、宽、高，默认全屏。等比例适配并居中，空白透出下层。图片 zoom 为中心放大终值 1–5 |
| 调色 | brightness 为 −1 至 1，contrast 和 saturation 为 0–3。HDR 按已标记的 HLG 或 PQ 走 SDR 映射。缺失色彩元数据需先核实 |
| 音量 | gain 为线性增益，0 静音，1 原始增益。fade_in 和 fade_out 用秒，作用于该片段音画。分离轨道可独立淡变。混音后限幅 |
| 字幕与标题 | 使用 text 代替 asset，按区间显示。size 为相对画面高度，y 为可移动高度的位置，color 为六位 RGB。中文需要本机相应字体。手动分行并审看，不自动规划避让 |

自定义复杂效果留待后续阶段。当前仅接受白名单字段，不把任意字符串作为滤镜或脚本执行。长片包含大量素材时注意系统命令行长度限制。

## 指定标题字体

用[资源库](resources.md)将字体加入当前工程并纳入提案。文字片段的可选 font 字段使用该字体的完整 SHA-256。不同标题可以使用不同字体。渲染时先校验源文件，再临时复制给 drawtext。不能将字体作为音画 asset 使用。实际审片检查缺字和布局，交付前检查 resource credits。
