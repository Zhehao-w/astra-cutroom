# Phase 0 技术调研

2026-12-12 · 上游文档和部分源码阅读。未安装候选引擎，未运行基准测试。以下采用建议均须经过相同输入、相同修订任务和实机验收。

## 创作与工程参考

| 资料 | 具体借鉴 | 在本项目中的取舍 |
| --- | --- | --- |
| [ai-video-editing-skill](https://github.com/znyupup/ai-video-editing-skill/blob/main/SKILL.md) | 分析、确认、渲染顺序和叠图后音轨丢失的排查经验 | 保留确认点与音轨检查，取消题材、章节和浏览器界面假设 |
| [cutscene 清单](https://github.com/BryceOB13/cutscene/blob/main/docs/edl.md) 与 [校验实现](https://github.com/BryceOB13/cutscene/blob/main/src/cutscene/core/edl.py) | 节拍与字幕锚点、选镜理由、可定位的错误和修复建议 | 用稳定 ID 跟踪编辑对象。验证替换、变速、转场后锚点是否仍指向正确事件 |
| [OpenStoryline](https://github.com/FireRedTeam/FireRed-OpenStoryline/blob/main/src/open_storyline/agent.py) | 将工具、专项知识和产物存储分开 | 复用职责划分，交互和主调度留给 Astra |
| [cut-as-code](https://github.com/WhiteTowerAI/cut-as-code) | 跨任务复用素材分析证据、按对白选择补充镜头 | 支持无对白素材，不让转录成为所有任务的前置条件 |
| [Cuttingfloor](https://github.com/mvp2o-ai/cuttingfloor) | 修改返回新时间线与预览，可回到旧结果 | 保留旧清单与必要预览，长期工程独立保存，避免依赖服务缓存 |
| [Codex 子代理](https://developers.openai.com/codex/subagents/) | 子代理可按任务指定模型和推理强度 | 查询当前可用模型，Luna 仅辅助，评估结果质量及委派开销 |

## 当前首选：先验证最小工具集

**以上项目仅供阅读，没有一个被选为必装依赖。** 先让 Astra 结合源素材、普通文件和少量自有脚本完成一个工程。以现有 Python、[FFmpeg 滤镜与编码工具](https://ffmpeg.org/ffmpeg-filters.html) 和 ffprobe 做执行基线。具体可用能力取决于设备上的构建。

| 问题 | 首先采用 | 何时才评估外部组件 |
| --- | --- | --- |
| 选镜与检索 | Astra 看图、听审、描述事件，脚本按源时间取样、查记录、回看 | 漏检有规律且影响成片，才比较额外切镜检测。向量库仍延期 |
| 编排与修订 | Astra 维护可读的创作清单，脚本解析锚点、检查冲突并生成渲染参数 | 现有路径无法可靠表达跨轨编辑，才试一个专业引擎 |
| 标题、贴图、动效 | Astra 设计构图和关键帧，复用现有字幕与合成能力 | 中文排版、复杂运动或透明合成未达标，才评估单项扩展 |
| 字幕与音频 | 优先使用已有字幕、源音轨、基础混音和可用的时间信息 | 需要可靠逐句时间码且现有能力不足，才验证一个专用 ASR。分离与降噪按任务独立评估 |
| 主体处理 | Astra 定义主体、关键位置和遮挡，先用关键帧实现 | 连续遮挡、边缘闪烁等问题影响验收，才比较专用跟踪或分割模型 |
| 审片 | Astra 看实际输出并听声音，脚本检测时长、黑帧、静音和音轨 | 有稳定漏检证据再增加专项测量。无需额外审片 Agent 框架 |

## 技术储备和排除理由

- [OpenTimelineIO](https://opentimelineio.readthedocs.io/en/latest/tutorials/otio-timeline-structure.html) 仅参考轨、嵌套、转场语义。无需第三方工程交换，不预设相关运行库。
- [MLT](https://www.mltframework.org/docs/melt/) 的多轨合成与 [GES](https://gstreamer.freedesktop.org/documentation/gst-editing-services/ges-enums.html) 的波纹编辑用于理解边界案例。暂缓引擎集成，不并行维护多个后端。
- [Remotion](https://www.remotion.dev/docs/renderer/render-frames) 提供透明帧输出思路。暂不为一般图文引入额外浏览器环境。
- [whisper.cpp](https://github.com/ggml-org/whisper.cpp) 可作语音转录对照。[SAM 2](https://github.com/facebookresearch/sam2) 的 Windows 安装指南推荐 WSL，部署成本须单独核算。两者尚未通过维护和设备筛选，不要求安装。
- [Demucs](https://github.com/adefossez/demucs) 作者说明已不再积极开发。排除出当前选型。保留人声分离的产品目标，待需要时重新调研受维护的实现。

## 新依赖的准入与退出

1. 写清基线在哪个样例、哪段时间失败，记录画面或听感证据。先验证能否调整 Astra 的处理思路、脚本或已有滤镜解决。不能仅因上游项目功能多就引入。
2. 在拟采用时核查最新受支持版本、近期实质维护和兼容修复、问题响应及目标平台支持。对明显陈旧、归档失维、依赖过时接口或无法核实维护状态的方案，排除或保持未采用。
3. 从 Astra 实际操作验证。能否无界面重复调用、指定输入输出、定位失败、读取结果、局部重试？AI 工具是否支持当前工作流？普通媒体工具只需稳定、可检查的调用接口。要求固定旧模型或另起一套 Agent 调度的方案淘汰。
4. 用同一工程比较 T02、T04、T05、T08、T10 中的适用项。排除丢轨、漂移、色彩错误和无法复现的选项。记录渲染用时、磁盘、峰值内存与显存、维护代价和卸载后的回退路径。没有明确收益就保留基线。
5. 记录版本、核查日期、上游链接、平台证据以及源码、二进制、插件、权重与字体的许可条件。安装体积遵守 D08。依赖失维时按相同样例复核替代方案。缺少组件不得无提示地省略已承诺的效果。

本轮仅完成文档筛选，不宣称任何第三方扩展已通过活跃度审计、分发许可审查或双平台测试。
