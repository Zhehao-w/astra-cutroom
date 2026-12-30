# Phase 7.3 · 创作 Cloud 与 Google Drive

把开发和创作分开。创作线程只读项目代码，使用仓库外的私人工作区。用户在本机剪辑时仍按[本地手册](release.md)运行，无需云端账号。以下命令在 Cutroom 仓库根目录执行，ENV 是可复用的环境目录，JOB 是本次工程目录，务必分开。首次恢复时 JOB 必须尚不存在。

## 给新创作线程的启动指令

将下面这段交给新线程，按本次任务补充 Drive 链接、交付范围和要求。

> 你是 Astra Cutroom 创作线程，负责照片精修和视频剪辑。使用 GitHub 的 Zhehao-w/astra-cutroom，读取 SKILL.md 和 references/cloud.md，按需读专项手册。只读代码，不推送、不发布。先核对版本、工作区和任务所需依赖，优先复用，缺少的 Python 包按需隔离安装。按用户指定的 Google Drive 目录读取原始文件，核对文件名、数量、指纹和可用空间。原件只读，私人素材和工作文件放在仓库外，不建立长期身份档案。独立照片按 references/photos.md 处理。社交分享兼顾打印时优先横版 4:3、竖版 3:4，构图需要时可灵活调整，保留原片和裁切配方。授权自由修图时，逐张自主决定构图、调色和美颜幅度，重点照片可大胆重构。旅行照优先保留能交代地点和经历的环境，允许背景稍杂，重点对照原片复查大幅裁切。对已选人物按需选用脸型与五官调整、肤质与唇色修饰，以及照片局部瘦腿、收腹。自由美颜时默认追求白皙红润、细腻通透的肤质，无参考图也可直接试调。保留光影、纹理，检查脸与颈肩、手臂的衔接。生成式修改需明确选区和授权。视频先看听素材、提出剪辑思路，等用户确认后再剪，给预览并支持局部修改。仅将已授权的预览、成品和恢复资料分别写回指定目录，核验写回结果并返回链接。项目中途不要升级代码。若有旧工程，优先核对快照与实际授权，不重新初始化或自行批准。

## 环境与连接

- 可用 Linux Cloud 工作区，Git、Python 3.10+，使用隔离安装时还需 venv、pip 和对应平台的 wheel。开发测试使用 Python 3.12。视频需配套 FFmpeg、ffprobe 和 libx264、AAC，中文字幕检查字体和滤镜。CPU 可工作，GPU 非必需。2 核 8 GiB 可先做短片和照片。大批素材按空间和实际负载调整，不能只看机器型号。
- GitHub 需要仓库读取权限，已有检出或可克隆时无需写权限。Google Drive 连接器需可读取本次素材和下载原始二进制文件。需要回传时还需目标目录的新增文件权限。连接器由会话使用，不把 OAuth、分享令牌或密钥写入 CLI。无需挂载 Drive 或另建服务账号。
- 按需放行 Git 远端、Python 包索引及其文件下载域名，或使用已有环境。使用图像编辑工具、专用模型与转录均为可选。新线程不假定继承前一次机器的安装和缓存。不要将唯一副本留在临时目录。
- 私人目录按项目分开，可使用 Inbox、Projects、Previews、Deliveries。创作线程按用户给的目录链接或文件 ID 解析位置，核对共享范围和写入授权，不自动创建公开链接。只授权读取时，将结果留在当前任务，不外发。

## 开机检查与更新

```sh
python scripts/cutroom.py -p ENV cloud check --remote --smoke
python scripts/cutroom.py -p ENV cloud setup --profile photo --smoke
python scripts/cutroom.py -p ENV cloud setup --profile portrait --models MODELS --smoke
```

只运行所需档位。默认 video 检查 FFmpeg 和 ffprobe。photo 检查 Pillow、pillow-heif、NumPy 和 OpenCV。portrait 还需视频工具、MediaPipe、关键点、分割和 SFace 匹配模型。人像分析使用 SFace 进行镜头内跟踪，即使不建人物档案也需通过 matching 检查。权重来源、大小、许可和指纹见[人像说明](../docs/PORTRAIT.md)。使用已获授权的模型目录，不自动下载模型。缺系统库时优先使用可用环境或隔离补齐，例如 Linux 上的 libGLESv2。缺 FFmpeg 时提供全局安装或隔离目录加入 PATH 的选择。一次新增下载合计超过 1 GB 先说明并取得同意。

check 只检测，只有 --remote 查询 origin/main。setup 先尝试当前解释器。缺包时才在 ENV 的 .venv-photo 或 .venv-portrait 创建或复查独立环境，安装对应的二进制包。只对自己创建的可信环境运行 setup。重试前处理安装错误。以返回的 python 路径执行下列命令，不能凭命令成功退出推断 ready 为真。检查 missing_packages、missing_tools、checks 与 smoke，硬件编码探测失败不妨碍已验证的 CPU 渲染。

version.commit 和 version.main 是本地与远端提交。same_commit 为 false 只代表不同。仅在新任务开始前或用户要求更新时，确认 origin 为目标仓库、工作区干净、当前处于可快进的工作分支，再运行 `git pull --ff-only origin main`，复跑检查并记录版本。分叉、未提交修改、分离 HEAD 或网络不可用时保留现状，必要时使用独立检出。恢复旧工程优先使用快照对应的可信代码版本。

## 从 Drive 分批收料

1. 使用连接器分页列出授权范围。核对快捷方式的实际目标。先读每个目标的元数据，取得文件 ID、文件名、字节数、MIME、可用校验值和版本。不要从缩略图或文件名推断内容。先用一张照片和一段代表性视频验证下载、解码和空间。读取 Google Drive 存储的媒体时使用原文件下载，如 fetch 的 download_raw_file=true、include_base64=false。使用返回的可读取工作区路径，若只有文件引用则先通过会话文件工具落地。连接器不可用、无下载权或大文件传输失败时明确报告缺件，不绕过权限。
2. 在仓库外创建 JOB，将下例替换为真实元数据后写成 JOB/drive.json。size 为字节数。可选 sha256、md5 使用小写十六进制。仅有大小时，首次导入后记录本地 SHA-256，不能据此证明远端内容一致。版本不明时复查下载前后元数据。保留旧条目的指纹，避免用新列表覆盖旧绑定。素材与照片蒙版、候选图、字体等辅助文件宜分开管理，避免把辅助图误选进视频。

```json
{"files":[{"id":"drive-id-1","name":"原片.HEIC","size":"3720901"},{"id":"drive-id-2","name":"实况.MOV","size":67108864}]}
```

```sh
python scripts/cutroom.py -p JOB cloud plan --reserve-mib 1024
python scripts/cutroom.py -p JOB cloud stage drive-id-1 DOWNLOADED_FILE
python scripts/cutroom.py -p JOB cloud plan
```

3. plan 扫描清单和已有文件。默认预留 1024 MiB，用余量的一半安排批次，为下载副本和校验副本留空间。可另给 --budget-mib 限制每批输入量。渲染、打包、精修中间片和其他任务的空间要另外算入 --reserve-mib，stage 使用同一预留值。先看 blocked、damaged 和 fits_together。超限时缩小任务或扩容，不自动压缩原件。suggested_workers 是按 CPU 和内存上限估计的并发建议，未知时从 1 开始。照片和视频精修优先串行。
4. 按 batches 逐项下载并 stage。CLI 验证尺寸、已有指纹，写入 media/内容摘要.后缀 并更新 drive.json。重复内容复用，同名不同内容分开。损坏文件不会覆盖。每批之间重跑 plan，ready 按 Drive ID 返回校验过的相对路径。照片用这些路径在 JOB/photos.json 写配方，逐批调用 photos。仅在确认备份、授权和可重新下载后回收不再需要的工作副本。脚本不删除下载或源文件。
5. 视频先核对本次全部候选能同时容纳，再 init 和 scan JOB/media。scan 会替换当前候选集合，禁止把分批下载误当作增量扫描。放不下时可按独立批次先看素材做记录，再集中下载入选原片组成正式工程，向用户说明未覆盖内容。已有工程执行 status --verify，缺件优先按原 ID 补齐。使用 clean --limit-mib 数值 预查可重建缓存，预算参考 cache_mib。确认清理范围后再加 --apply，不能用它清理原片。

## 快照与恢复

```sh
python scripts/cutroom.py -p JOB cloud snapshot BACKUP.json
python scripts/cutroom.py -p NEW_JOB cloud restore BACKUP.json --sha256 TRUSTED_SHA256
python scripts/cutroom.py -p NEW_JOB cloud plan
```

- 快照保存 drive.json、代码版本、已有视频工程提案、反馈、时间线和交付记录。照片需显式加 --photos，包含 JOB/photos.json，其中源图、参考、蒙版、候选和 LUT 均须使用清单中已绑定的 media/ 相对路径。快照可能包含人脸框、文件名、私人笔记和路径，按私人资料处理，仅在用户同意时写回 Projects。每次用新文件名，在可信的交接记录保留 Drive 文件 ID 与返回的 SHA-256。
- 快照不含原件、缓存、模型、实际成品或私有人像中间片。检查 external 中未映射素材、视频 LUT、人像依赖和历史成品摘要，按授权另行保管。需要完整迁移时参考 [pack](workflow.md)。未保存的外部草稿和多版本配方也要另行备份。
- 从已知可信项目取回快照，按交接记录核对哈希，只恢复到新目录。对 fetch 返回的文件 ID 用 plan 和 stage 补齐原片。已绑定的同名文件内容改变时停止，不能抹去旧哈希。视频再用 status --verify 检查素材、LUT、人像绑定和旧交付，缺件仍需单独取回。没有必要重新 scan 或变更用户已确认的提案。预览和审片证据按需重建。照片按原配方重新运行，无法取得原始候选时先报告。

## 回传与交接

按用户明确指定的目录分别上传预览、交付物和私人快照。使用连接器新增文件并带上版本号，原件与旧版都不覆盖。视频正式交付前完成 screen、verdict、deliver。上传后重新读取元数据，核对目标目录、大小和可用摘要。大文件失败或无法核验时标明状态，不报成功。返回用户可打开的 Drive 链接，保持原共享设置。

跨线程交接只需记录代码提交、快照 ID 和可信 SHA-256、素材和输出目录链接、最新提案与授权范围、外部依赖、未完成项及用户下一步要看的版本。没有单独授权时不把原件、快照或人像资料发送到开发线程。
