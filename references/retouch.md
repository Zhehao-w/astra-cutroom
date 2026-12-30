# 人像精修与静态校准

用于单张照片或已提取的定格画面。先核对用户想调整的人物、参考方向、保存范围和[运行环境](../docs/PORTRAIT.md)。以下命令在仓库根目录运行。替换路径和人物编号，所有分析目录与预览目录都放在仓库外。

## 一次校准

1. 用 [faces](faces.md) 在相同尺寸检查候选的编号和位置。编号只在这张照片内有效。人数、位置或遮挡有疑问时换一张参考。不要默认修饰同框的其他人。
2. 根据说明或参考图填写 [look.json](profiles.md)。单次试算只需该文件。已建档时，可以把 profile plan 的标准输出原样保存为 UTF-8 的 plan.json，保留各档对应的 choice。校准应使用同一份计划，避免重复缩放已确认的参数。
3. 使用 retouch 生成对比图。先看整脸再放大眼下、眉毛、鼻翼、发际线、下颌和牙齿，检查眼镜、背景、同伴和原有表情。效果不合适就修改参数重试，输出到新目录。
4. 首次校准按用户选定的效果确认。保存时用原 plan 的 choice 和原参数文件调用 profile confirm。仅临时处理时无需建档。脚本不会自动写回人物档案。

```sh
python scripts/cutroom.py faces PHOTO EVIDENCE --models MODELS --size 1600
python scripts/cutroom.py retouch PHOTO PREVIEWS --models MODELS --face 1 --look look.json --compare
python scripts/cutroom.py retouch PHOTO CALIBRATION --models MODELS --face 1 --look plan.json --compare
python scripts/cutroom.py retouch PHOTO SINGLE --models MODELS --face 1 --look look.json
```

--size 为预览长边上限，320–2160，默认 1600，不放大小图。对同一张图应用相同设置时可以重复 --face，例如 --face 1 --face 2。确认比较图中的实际对象与目标一致。过小、相互重叠或分析结果需要复核的脸会中止处理。单独给两人试不同参数时分别从原片生成，避免反复处理上次输出。

## 输出与限制

- 单次生成 proposed.png。加 --compare 时，纯参数输入按 0.6、1、1.3 倍生成试算档位，按字段范围截断并去重。plan.json 则逐项使用计划中的完整参数。compare.png 按原始裁切、各档候选顺序排版，标签为 ORIGINAL、LIGHTER、PROPOSED、STRONGER。看标签选择，不依赖固定象限。
- 预览统一使用 8 位 sRGB。原始对照使用相同方向、缩放和颜色变换。带 RGB ICC 的照片转换到 sRGB，无配置按 sRGB 解读。输出只带 sRGB 配置，未复制原片 EXIF。不要把预览当作保留 HDR、透明度、P3 或原始尺寸的交付版。输出目录含私人图像，未授权保留时清理。
- 按[肤色与肤质](photos.md#肤色与肤质)先试无参考参数。evenness 柔化斑驳，smooth 磨皮保留部分高频纹理。瑕疵修正针对暗色小斑点，不能可靠区分痣与临时瑕疵。提亮与肤色调整在保护蒙版内进行。牙齿修饰仅作用于唇内较亮、色差小的区域。遮挡、彩色灯光和大侧脸都可能引起偏差。
- 眼部和鼻翼在脸内调整。下颌按连续轮廓塑形，嘴唇周围保留保护区。先单独试 jaw，再按需调下颌角、脸颊或下巴。旧计划可直接读取，但同一 jaw 数值的效果已有变化，请重新看图确认。
- 检查下巴两侧弧度、嘴角、眼镜框、发丝和衣领。紧贴脸缘的背景可能随动，发现弯曲就减弱或关闭塑形。极端姿态或轮廓异常时改选清晰帧，或将五项轮廓参数归零。单帧效果不能代表视频跟踪稳定性。

确认后可用[独立照片导出](photos.md)渲染原尺寸副本。命令返回的 selection 包含该原片的指纹、分析长边、选中编号和对应脸框。仅用于该图校验，不能写入通用偏好或跨图复用。
