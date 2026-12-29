# 本地部署与候选版验收

在 Windows 11 和 Apple Silicon Mac 上各保留一份独立工作区。仓库、素材、工程、资源库、人像私有目录分别放置。日常无需跨机同步。

独立创作 Cloud 的环境检查、隔离安装、Drive 收料、版本更新及换线程恢复见[远程工作手册](cloud.md)。

## 首次使用

1. 取得仓库，记录 `git rev-parse HEAD`。让 Codex 在该目录读取 SKILL.md。无需安装 GUI。先检查 Codex 可用的 Python 3.10+，Windows 可用 `py -3`，Mac 可用 `python3`，以实际检查结果为准。
2. 在仓库根目录运行下列命令。FFmpeg 和 ffprobe 应来自同一套工具。缺失时给用户全局安装或仅在当前会话的 PATH 前加入独立 bin 目录两种选择。检查命令不会安装软件。下载总量超过 1 GB 时先确认。
3. 基础剪辑不依赖第三方 Python 包。需要跟踪、同步或人像时，按[人像依赖与校验表](../docs/PORTRAIT.md)在独立环境内配置所需项。使用同一个解释器执行检查和剪辑。权重单独存放，先核对来源与许可。

```text
python scripts/cutroom.py doctor --smoke
python scripts/cutroom.py tools --check
python scripts/cutroom.py portrait-doctor --smoke --models MODEL_DIRECTORY
python -m unittest discover -s tests -v
```

第三条仅在配置人像功能后运行。doctor 的 encoders 只列编译支持。smoke 实际编码并解码一秒 720p 合成音画。检查 libx264 和 AAC 往返。Windows 再看 h264_nvenc，Mac 看 h264_videotoolbox。unavailable 表示未编入，failed 表示实际试跑失败。硬件探测不会切换渲染器，当前渲染使用 libx264。检查测试输出中的 skipped。诊断报告可能含本机路径，分享前去除。

## 创作协作与降级

- Astra 按[委派手册](luna.md)主动分派可核验的重复文本任务。模型与档位由当前 Codex 会话提供。doctor 只诊断本地工具，CLI 不启动子代理。缺少 Luna 时照常完成剪辑。
- 有本地 whisper-cli 和获准模型时可做转录，缺少时听写或用 transcript 导入时间段。校对人名和语气后再写字幕。无中文字体时选已授权字体资源。不能靠画面有字就认定没有缺字。
- 人像模型缺失时保留原片，未确认人物时不处理。已生成的精修中间片可在无模型环境下渲染。需要人声分离时先听原始声道，比较中心声道提取、对白增强、降噪与音乐避让。单声道或声像混杂时可能无法干净分离，报告残留和失真。当前未内置通用音源分离模型。

## 更新与备份

- 先停止写入，记录版本并检查 git status。保留本地新增脚本与测试，工作区干净且没有分叉时可用 `git pull --ff-only origin main`。分叉时先核对差异，避免覆盖本地工具。更新后复跑诊断，用工程副本检查 status --verify 和短预览。出现不兼容时用原提交与工程备份恢复到独立目录。
- 备份原件、工程目录（包括 .cutroom）、草稿、交付物和资源库。长期人像档案及[精修中间片](video-retouch.md)按授权单独保管。pack 不含私有中间片。需要以后原样重渲染时保留对应目录。仅保存参数重新生成时，内容指纹可能变化。
- 空间不足时先用 clean --limit-mib 数值查看预计释放量。确认范围后追加 --apply，只处理可重建分析缓存。手工处理私有中间片前确认没有待重渲染工程依赖它。失败后先 status --verify，按 workflow.retry_render 提供时间线摘要、模式和所需中间片，使用 produce 重试。不要复用半成品。

## 两台设备分别记录

记录系统架构、版本、检查结果、独立建项、中文路径、HEIC 方向、手机 HLG 转 SDR、中文字幕、首尾音画、长片耗时、峰值内存、工作盘余量和持续负载。分别检查 Windows 下文件占用与 Mac 的 ARM64 环境。使用同一套获准样本复看快速转头、多人交叉、遮挡、下颌和发际线，再完成提案确认、局部修改、正式导出、审片与恢复演练。真实成片和实机结果未齐前保持候选版状态。
