# 命令手册

从仓库根目录运行。下文 Python 指当前可用的 Python 3.10+ 解释器。所有命令返回 UTF-8 JSON。路径有空格时加双引号。示例里的项目、素材、ID 和版本号按实际替换。

首次部署、编码器实测与升级备份见[本地运行手册](release.md)。日常可跳过 --smoke。

## 收料与恢复

```text
python scripts/cutroom.py doctor
python scripts/cutroom.py doctor --smoke
python scripts/cutroom.py -p "../工程" init "用候选素材做一支精华，先看方案"
python scripts/cutroom.py -p "../工程" scan "../候选素材"
python scripts/cutroom.py -p "../工程" status --verify
```

以 doctor 的 missing、warnings 和具体编解码器为准。compiled_hwaccels 仅表示构建支持。GPU 为 null 表示未检测到信息。fonts 为字体查询结果，回退的 font_files_sample 不能保证中文字形。缺 Python、ffmpeg、ffprobe 时先查已有工具与路径，提供全局或隔离安装选择。常规命令不会安装软件。仅显式使用[创作 Cloud](cloud.md)的 cloud setup 时按需隔离安装 Python 依赖。新增下载合计超过 1 GB 先征得同意。

工程写入指定目录的 .cutroom/state.json，一次一个写入者。scan 递归扫描一个根目录，每次以该目录完整替换当前素材集合。移动后重新 scan 新根目录。按内容哈希归并相同文件，保留全部路径。同名替换使旧笔记退出搜索并撤销旧方案的活动状态。issues 需向用户说明。支持的后缀见 scripts/media.py 的 MEDIA，其他后缀、符号链接和隐藏工程目录不会作为候选导入。

status --verify 复核原件，needs_rescan 为真则重新扫描，resume_scan 指示中断的目录。retry 中的任务按源 ID 和参数重跑。失败信息与旧提案保存在工程记录中。抽帧和音频缓存按内容、参数、配方和工具版本校验。

### iPhone 实况照片

只剪动态部分时，把需要的 MOV 复制到本次候选目录，照片原件照常留在图库。无需逐张“存储为视频”。先用一张已知的实况照片试传，确认收到的视频能播放，再批量处理。

- **Mac + iCloud**　在“照片”中选中素材，使用“文件 → 导出 → 导出未修改的原片”。[Apple 说明](https://support.apple.com/zh-cn/guide/photos/pht6e157c5f/mac)中实况照片会导出为静态图和视频两个文件。可先导出到独立目录，再挑出 MOV。
- **Windows + LocalSend**　在 iPhone“照片”里批量选择，使用[导出未修改的原片](https://support.apple.com/zh-cn/111762)保存到“文件”。确认有 MOV 后，在 LocalSend 里按文件发送这些视频。直接从相册分享时，先检查接收端是否保留动态部分。
- **Windows + USB**　先确认所需原片已下载到手机。用数据线连接、解锁并允许访问。若资源管理器可见照片目录，复制所需 MOV 到本地。设备无法识别时参考 [Apple 的 Windows 导入步骤](https://support.apple.com/zh-cn/120267)。

scan 会读取候选目录内所有支持的文件。若同时放入 HEIC 和 MOV，两者独立处理。单独的静态图无法还原实拍动作，只有照片时先检查导出结果。若只补传了部分片段，合入原候选目录再扫描，避免替换掉其他素材。

## 看素材

```text
python scripts/cutroom.py -p "../工程" sheet ID --count 6
python scripts/cutroom.py -p "../工程" sheet ID --start 1.2 --end 1.8 --count 4
python scripts/cutroom.py -p "../工程" sheet ID --start 1.35 --count 1
python scripts/cutroom.py -p "../工程" audio ID --start 1 --end 2
python scripts/cutroom.py -p "../工程" note ID "索道前移，树枝掠过右侧" --start 1 --end 1.6
python scripts/cutroom.py -p "../工程" search "索道"
```

ID 为 scan 返回的 SHA-256 或唯一前缀。时间使用源秒数。区间左闭右开，静态图省略起止。sheet 每张 1–36 格，可分段多次运行。单格取起点，多格取均分区间的中点，时间为请求值，实际以解码帧为准。只取首条可用画面或声音轨。HDR 缩略图需要 zscale 与 tonemap。audio 生成分析用的 16 kHz 单声道 WAV，并报告平均与峰值 dB。note 默认 observation，也可用 --kind idea 或 --kind transcript。空参数 search 列出当前索引。

## 按需转录

```text
python scripts/cutroom.py -p "../工程" transcript ID "../对白.json"
python scripts/cutroom.py -p "../工程" transcribe ID --model "../已有模型.bin" --language zh
```

导入格式为 JSON 数组，例如 `[{"start":0.1,"end":0.8,"text":"出发！"}]`。时间相对原片。先核对再导入，重复导入会追加记录。自动路径可选，仅使用已有 whisper-cli 和本地兼容权重。可指定 --start 和 --end，结果自动换算为源秒数。模型结果保留 unverified 标记，仅跳过近乎数字静音的输入，环境声仍需人工或 Astra 复核。

## 提案和授权

在工程目录下准备普通 UTF-8 JSON 文件。shots 中的 note 是完整笔记 ID，来自 search 或 note 返回值。存在扫描错误时必须写 limitations。章节或备选方向可另附字段。

```json
{
  "idea": "先让观众跟着索道上行，等视野打开才揭示目的地。",
  "rhythm": "开头保留连续运动，把切点放在树枝掠过画面时。",
  "sound": "先核听原声，再决定是否引入音乐。",
  "shots": [{"note":"替换成实际笔记 ID","reason":"沿索道延伸的线条引导视线"}]
}
```

```text
python scripts/cutroom.py -p "../工程" propose "../工程/方案.json"
python scripts/cutroom.py -p "../工程" review
```

review 返回提案和对应证据文件。展示后等待真实用户反馈。以下为互斥示例，禁止批量执行。

| 用户意图 | 接在项目参数后的命令 |
| --- | --- |
| 要求重提 | decide 1 revise "换一个开头" |
| 仅许可片段 | decide 1 trial "只试开头" --scope "开头 3 秒" --trial-plan "../工程/试剪.json" |
| 已确认方向 | decide 1 approve "按第一版继续" |

重新 propose 会生成新版本，旧版本不可再批准。仅填写 scope 的旧试剪许可无法渲染。生成前应核对用户明确许可的范围及对应清单，见 [时间线手册](timeline.md)。

## 缓存

`clean --limit-mib 512` 预览本工程分析缓存缩减至 512 MiB 的候选，追加 --apply 执行。按最近使用顺序保留，限制仅作用于工具记录的可再生成文件。仅手动触发。文件清理后可用相同参数或 review 重建。勿把输出成片或原始素材放进缓存。

## 人像与照片

- [一次性工作流](portrait-session.md)涵盖 portrait-doctor --smoke、profile temporary、临时参数和隔离边界。
- [faces](faces.md) 辅助选片、定位和构图。[本地档案](profiles.md)仅限授权设备。
- [retouch](retouch.md) 对比静态效果，[photos](photos.md) 导出独立照片，[retouch-video](video-retouch.md) 生成单段视频审片副本。

## 共享资源

见[资源手册](resources.md)。resource add、fetch、search、locate 操作本地库。resource use、credits、detach 在指定工程内执行。先核对许可和内容，提案前纳入所需文件，交付前根据时间线核对署名。

## 参考手法

[参考拆解](techniques.md)使用 reference analyze 生成独立证据，reference save、search、show 管理版本化手法。带 techniques 的方案使用 propose DRAFT --library LIB。未引用手法的工程流程不变。

## 创作积累与工具

```text
python scripts/cutroom.py tools --check
python scripts/cutroom.py craft --library "../库" search --kind preset
python scripts/cutroom.py craft --library "../库" resolve --scene 对白
```

参阅[预设、偏好与经验](craft.md)和[扩展工具](tools.md)。capture、apply 和带 --review 的 save 需在 craft 前用 -p 指定工程。
