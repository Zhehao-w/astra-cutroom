# 单段视频人像预览

先确认素材允许分析。剪辑方案确认后，在本地用 [faces](faces.md) 查看轨迹，核对出镜时间、画面位置和人物。只给明确指定的人物套用[纯参数文件](profiles.md)。同一个人离开又回来可能分成两个编号，逐段核对再选择。切镜后不要默认沿用旧编号。

```sh
python scripts/cutroom.py faces CLIP NEW_SCAN --models MODEL_DIRECTORY --size 960
python scripts/cutroom.py retouch-video CLIP NEW_REVIEW --analysis NEW_SCAN --models MODEL_DIRECTORY --face 1 --look LOOK.json
```

- 使用本阶段生成的完整分析目录。无需 --details。预览按同一尺寸重跑模型，逐帧核对结果，避免把旧编号套到换过的素材上。若发生不一致，重新分析并人工核对人物。使用较长素材前先评估耗时。
- LOOK.json 使用 `{"format":"cutroom-look-v1","controls":{"smooth":0.3,"light":0.1}}` 这样的单档偏好。重复 --face 可给多段轨迹使用同一组参数。多人不同参数需分开试片，不能叠压预览。局部调整时改对应的参数文件，重新输出到新目录。
- preview.mp4 是按分析尺寸、源平均帧率生成的恒帧率 SDR 审片副本，带首条音轨（如有）。变帧率可能重复或跳过采样帧。HDR 只做 SDR 回看。保留原片用于交付。此命令不改时间线，不生成 HDR 母版。
- summary.json 按轨迹统计源帧。review.jsonl 用源帧号和秒定位，states 标记 ramp 渐入、applied 稳定处理、missing 未检出、review 需复核、overlap 人脸框重叠、unstable 跳变、geometry 尺寸或姿态不可靠。后五种状态暂停该轨迹的效果。fade 列出本帧提前减弱的轨迹编号。全部回退时也会生成预览，务必核对统计。
- 对照原片回放进入、转头、遮挡、回头和切镜处，检查同伴、发丝、嘴角、下颌、眼镜和亮度跳变。局部遮挡和相似人脸仍可能误判。不要仅凭统计接受成片。
- 预览和报告都含私人信息。放在仓库和可迁移工程之外，按授权清理。无需身份绑定，不更新长期档案。

## 全分辨率接入时间线

选人和预览通过后，对需要精修的原片单独生成中间片。先检查剩余空间。先准备已获方向确认的时间线草稿，优先只生成选段。目录放在工程和素材树外。

```text
python scripts/cutroom.py -p PROJECT retouch-video CLIP MASTER --master --timeline draft.json --clip shot1 --clip shot2 --limit-mib 2048 --analysis NEW_SCAN --models MODEL_DIRECTORY --face 1 --look LOOK.json
python scripts/cutroom.py -p PROJECT validate draft.json
python scripts/cutroom.py -p PROJECT render draft.json --portrait MASTER
python scripts/cutroom.py -p PROJECT produce TIMELINE --portrait MASTER --final
```

shot1、shot2 是时间线片段 ID，--face 仍为原片分析的轨迹编号。容量数字仅作示例。

- --timeline 从该工程的草稿读取原片时间和变速。可重复 --clip 精确指定片段，省略时取该原片所有画面片段。重叠和相邻范围合并，定格只取一帧。省略 --timeline 仍可生成整条中间片。
- 模型仍通览原片复核轨迹编号。区间模式只对选中源帧做原尺寸精修并写入中间片。summary.json 的 layout 按恒帧率记录左闭右开区间，processed_frames 是实际处理的源帧数，saved_frames 是省掉的恒帧率帧数。变帧率下两者之和不一定等于源帧数。区间清单与视频都要保留。
- 生成后可调整时间线顺序、缩短片段、复用已覆盖区间。扩大到未覆盖部分时会拒绝渲染，重新生成并更新 portrait。音轨始终按原片时间取用。
- 可选 --limit-mib 限制同一父目录下各私有输出目录中 portrait.mkv 的合计大小。建议用专门的父目录，串行生成。cache_bytes 表示本次生成后的合计字节。超限只丢弃未完成的输出，不删除旧文件。编码缓冲可能短暂超出预算，另留报告和临时空间。
- 发生轨迹跳变、姿态异常或重叠后，恢复期 settling 使用原画。连续稳定约 65 毫秒后，用约 160 毫秒平滑恢复。若反复失稳，优先保留原画。检查 review.jsonl 中的原片帧号和状态，特别是重新入镜、连续侧脸和切点。

生成后检查 summary.json 的 size、bytes、counts、inactive_tracks 和 review.jsonl。若轨迹全程暂停或局部回退，回看原片并核对人物。把返回的 portrait 值填入草稿中对应视频片段的同名字段，asset 继续使用原片。每个不同中间片传一次 --portrait。相同原片的其他片段可不指定 portrait。变更局部参数时输出到新目录并仅替换目标片段的绑定，仍走正常修订与确认流程。

模型按原分析尺寸复核轨迹，关键点和皮肤蒙版映射回旋转后原尺寸，在原尺寸像素上处理。当前要求偶数宽高。portrait.mkv 使用 FFV1 保存 8 位 SDR RGB 处理结果，不带声音。按平均帧率重新采样，变帧率素材可能重复或跳过帧。时间线从原片读取音轨，只执行一次 HDR 转 SDR。中间片属于私人素材，不会随 pack 复制。文件缺失、换源或内容改变都会阻止渲染。恢复时提供匹配目录，明确回退原片时另存去掉 portrait 的草稿。
