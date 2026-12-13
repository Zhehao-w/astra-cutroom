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
