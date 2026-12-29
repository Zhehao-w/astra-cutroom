# Astra Cutroom

让 Astra 先看素材，与你确认创作方向，再在本地剪出可继续修改的作品。

**Phase 6 候选版基础上继续开发 Phase 7。** 见[本地部署、升级与排障](references/release.md)。全分辨率 SDR 人像精修支持按时间线选段生成、容量预算和失跟后的渐入恢复，真实复杂成片和 Windows 11、M2 Mac 验收待完成。轨道边界、字幕越界、固定字幕跨镜和历史交付均已增加检查。

已支持本地收料、抽样、素材记录、提案证据和分版本确认。Astra 负责看素材和写方案。CLI 本身不会调用云端模型。确认后可按[时间线手册](references/timeline.md)生成预览与 SDR 成片。已接入[审片、局部修订与工程打包](references/workflow.md)。创作审阅需由 Astra 实际观看和听审，脚本负责检测、定位和校验。

[Phase 4.5 人像与照片](docs/PORTRAIT.md) 已提供开发版。Cloud 临时参考和参数导入见[一次性人像工作流](references/portrait-session.md)。使用 `python scripts/cutroom.py portrait-doctor` 离线检测可选能力。通过 [faces](references/faces.md) 分析单图与视频中的人像区域。通过[人物档案手册](references/profiles.md)管理本地偏好和临时参数，用 [retouch](references/retouch.md) 查看单张照片的原图和多档精修效果。 可按轨迹查看[单段视频精修预览](references/video-retouch.md)和回退记录。 [photos](references/photos.md) 支持独立照片原尺寸导出、统一调色、逐张覆盖和失败重试。Phase 7.1 新增 sRGB 精修配方、局部蒙版、降噪锐化、手动镜头校正、按人美颜和同源对比。Phase 7.2 支持[局部生成与扩图](references/photo-patches.md)，可从当前会话工具或用户文件取得候选，在本地校验并合成 PNG。

[Phase 5.1 资源库](references/resources.md) 支持跨工程复用音乐、音效、字体、图片和视频。优先查本地，按需获取经过核对的 HTTPS 直链，打包时按记录决定能否复制原文件。

[Phase 5.2 参考拆解](references/techniques.md) 提供画面突变与声音起点线索。Astra 结合语境提炼手法，用当前素材的观察解释如何改编。

[局部预设和经验](references/craft.md)可跨工程复用字幕样式、调色或混音参数，并按场景管理已确认的偏好。用 `python scripts/cutroom.py tools --check` 查看命令和[扩展工具](references/tools.md)的滤镜支持。

## 从预览到交付

1. 完成预览后运行 screen，查看文件、关键画面、听审副本和技术提示。Astra 记录 verdict 并处理发现的问题。
2. 用户指定局部修改时，用 locate 定位镜头，以 revise 比较修改前后清单，用 produce 重做并复看受影响区间。
3. 正式质量版本通过独立审阅后用 deliver 登记。按需 pack 导出工程目录，含可复用原片、LUT 和已登记成片。不要将含私人素材的工程分享给无关人员。

本机是默认执行环境。Phase 7.3 支持在独立创作 Cloud 中使用 Google Drive 原件，按资源预算分批收料，保留版本和可恢复的轻量工程记录。使用[创作线程启动指令和操作手册](references/cloud.md)检查环境、连接器、原片及回传结果。CLI 不持有 Drive 凭据。

## 调色

通过[调色手册](references/grading.md)查看样帧与示波器、拆解参考色彩、生成或导入 3D LUT，再将素材校正、单镜头、场景和全片风格按层组合。按需把色彩样帧纳入创作提案。渲染后可检查剪点两侧的色差。当前交付 SDR，Log 还原仍在路线图中。

## 视听增强

混合横竖素材时可用 [picture.cover](references/effects.md) 选取铺满画框的区域，并通过关键帧移动取景。

按[视听手册](references/effects.md)使用运动关键帧、跟踪调色、图层蒙版、固定背景抠像、防抖、降噪、对白增强、配乐避让和多机位音频对齐。跟踪和同步给出可检查的候选。通用主体分割和高质量音源分离尚未验收。

## iPhone 实况照片

只想剪动态部分时，直接将导出的 MOV 放进候选目录，无需配套照片或逐张转视频。见 [Mac、Windows 和 LocalSend 导入说明](references/commands.md#iphone-实况照片)。

## 运行前期流程

需要 Python 3.10+、FFmpeg 和 ffprobe。渲染基线在 FFmpeg 7.1.5 验证，使用 libx264，审片使用 blackdetect、silencedetect、volumedetect，可选用 freezedetect 检查近静止区间，文字需要 drawtext 和对应字体，HDR 输入需要 zscale、tonemap。新调色路径按需使用 lut3d、blend、gblur、noise，样帧分析使用 histogram、waveform、vectorscope。基础剪辑与渲染无需第三方 Python 包。自动分析命令 track、sync 可选用 NumPy。让 Codex 读取 [SKILL.md](SKILL.md)，提供工程与候选目录，要求先给方案。也可在仓库根目录手动检查：

```sh
python scripts/cutroom.py doctor
python scripts/cutroom.py -p "../我的工程" init "用这批素材做一支短片，先给我看方案"
python scripts/cutroom.py -p "../我的工程" scan "../我的素材"
python scripts/cutroom.py -p "../我的工程" status --verify
```

按系统替换 Python 命令和路径。新建时只运行一次 init。扫描会按目录更新整个候选集合。工程记录写在指定工程的 .cutroom 内。详细步骤见 [命令手册](references/commands.md) 和 [看素材与提案](references/editorial.md)。

运行回归测试用 `python -m unittest discover -s tests -v`，测试只在临时目录创建合成样本。

设计从 Astra 直接理解、编排与审片开始。优先复用本机工具和少量确定性脚本，外部项目只提供参考。新增依赖需要证明能力收益、维护状态与当前 AI 工作流的适配性。

## 完整版目标体验

> 把这个目录的素材剪成精华。开头可以整点活，保留现场声音。先给我看想法和关键画面。

1. Astra 通览候选素材，回看潜力片段。用代表画面解释选镜理由，必要时提供不同方向供比较。短片无需分章。
2. 用户确认方向后，Astra 编排镜头与声音，在本机渲染，实际观看、听审并优化预览。
3. 用户说「把开头换掉，后面保持不变」时，Astra 复用工程，说明受影响的衔接，交付修订版。
4. 最终保留成片和可恢复的工程。后续通过 Codex / Astra 继续修改。

Windows 是主力平台，M2 Mac 可独立完成常规剪辑。项目不提供 GUI。剪辑工具在本地运行，Astra 和可选的 Luna 仍可能使用云端推理。

## 文档导航

| 想了解什么 | 阅读入口 |
| --- | --- |
| 本轮进展与下一步 | [进度](docs/PROGRESS.md) |
| 用户体验、创作权限、范围 | [产品需求](docs/PRD.md) |
| 工程结构、时间线、恢复规则 | [架构](docs/ARCHITECTURE.md) |
| 候选工具、参考项目及比较方法 | [技术调研](docs/RESEARCH.md) |
| 已决定什么、为什么、哪些尚未决定 | [决策记录](docs/DECISIONS.md) |
| MVP、完整版本及延期项 | [开发路线](docs/ROADMAP.md) |
| 怎样证明能剪、能改、能恢复 | [验收与测试](docs/TESTING.md) |
| 给后续开发会话的约定 | [AGENTS.md](AGENTS.md) |

**里程碑**　Phase 3 是内部 MVP，Phase 6 才是完整版本验收。MVP 用于验证创作与修改流程，功能上线状态以进度记录为准。
