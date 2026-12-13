# 一次性人像工作流

适合在个人设备临时试片，或在明确授权的 Cloud 任务里使用当次素材。Astra 先核对哪些人物可处理、哪些照片仅供参考、哪些结果允许保留。普通素材、参考照片和处理输出分开放置。不要把私人参考放进 scan 的素材树。

## 1. 检查当前设备

```sh
python scripts/cutroom.py portrait-doctor --smoke
python scripts/cutroom.py portrait-doctor --smoke --models MODELS
```

在当前解释器下离线生成测试文件，检查照片读写、中文路径、偏好往返、输出复用、视频编码与合并。指定模型目录后还会校验三个权重并用合成输入试运行。查看各项 status，未指定模型时 not_requested 不代表模型通过。依赖、平台和验收边界见[设备检查](../docs/PORTRAIT.md)。只用纯参数时可以跳过模型。

## 2. 取得本次参数

已有本地偏好时，只在用户自己的设备上从[本地档案](profiles.md)导出 neutral.json。不要把长期档案或匹配特征上传到 Cloud。也可以根据当次需求直接编写纯参数文件，无需建档。示例文件 change.json 只调整两个值。

```json
{"format":"cutroom-look-v1","controls":{"light":0.18,"smooth":0.34}}
```

以下命令按需选择。临时模式拒绝 --vault，默认只将结果返回给调用者。带 --output 才新建可直接用于精修的纯参数文件，已有文件不会被覆盖。

```sh
python scripts/cutroom.py profile temporary --look neutral.json
python scripts/cutroom.py profile temporary --look neutral.json --override change.json --output session.json
python scripts/cutroom.py profile temporary --photo before.heic --face 1 --models MODELS
python scripts/cutroom.py profile temporary --photo before.heic --face 1 --after after.jpg --after-face 1 --models MODELS --look neutral.json --override change.json --output trial.json
```

- 没有基准时可只传 --override。逐字段合并，显式 0 表示关掉。未知字段、重复键、非数值和越界值会被拒绝。输出文件只含格式和合并后的 controls。标准输出另列试算选项，不能把整份报告当偏好文件。
- 没有参数时只分析参考，不凭单张照片推测美颜强度。先用 [faces](faces.md) 在 1600 长边核对要选的脸。单图返回蒙版内 RGB 均值和对比度统计。配对模式仅用于同一人物的原图和精修图，核对匹配后再给差值。不同人物或不同拍摄条件由 Astra 直接看图拆解。读数未统一 ICC，不能直接当调色目标。
- 模型匹配特征只在进程内使用。临时报告省略位置、标识、绑定令牌和匹配特征。报告中的颜色统计与偏好仍限本次使用。仅原图配精修参考时，由 Astra 结合对照提出参数，经预览确认后再套用。

## 3. 使用和清理

1. 首次校准用 [retouch](retouch.md) 对目标图生成多档对比。明显改变五官、强光或不确定的匹配要单独复核。确认后使用实际选中的 controls。
2. 照片按 [photos](photos.md) 将参数和每张目标图的 selection 分开填写。视频按 [retouch-video](video-retouch.md) 核对目标轨迹。参考照片的编号不能复用于另一张照片或视频。
3. 只交付约定的图片或视频。内部临时分析目录正常退出时自动清理。显式输出的预览、参数、清单、报告、用户上传的附件与聊天记录不会由 temporary 自动删除。按约定清理本次工作副本，不动原件和长期档案。

## 数据边界

工具在新建的分析、预览、照片版本和档案目录写入 .cutroom-private 和目录内的 .gitignore。scan 跳过这些树，也识别含 portraits.private.json 的旧档案目录。已登记素材在读取和 pack 复制时复查，失效项会提示缺失。重新扫描前先检查是否有旧索引。以上标记不提供加密或系统访问控制。不要主动移除标记、强制提交或把私人内容写进剪辑备注。

旧版未标记的预览、原始参考、复制到目录外的副本，以及独立 JSON 文件需自行隔离。确需将精修成品作为剪辑素材时，仅把选定的成品复制到普通候选目录，保留报告和参考在原位置。不要直接扫描整个工作目录。
