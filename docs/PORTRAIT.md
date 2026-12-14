# Phase 4.5 人像分析、美颜与独立照片

2026-12-13 · 4.5.1 为技术验证。4.5.2 已接入[逐帧分析](../references/faces.md)，4.5.3 支持[本地档案与参数校准](../references/profiles.md)。4.5.4 已接入[静态精修与多档对比](../references/retouch.md)。 4.5.5 支持[视频人像预览与回退](../references/video-retouch.md)。 4.5.6 支持[独立照片与批量导出](../references/photos.md)。

Phase 6 支持[全分辨率 SDR 时间线接入](../references/video-retouch.md)，实拍动态一致性仍需验收。

## 选择与证据

| 环节 | 采用的候选与理由 | 适用边界 |
| --- | --- | --- |
| 检测、表情、关键点 | [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) 提供 478 点、52 项表情系数。[视频模式](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker/python) 可按时间戳处理，省去单独检测器 | 需要独立关联多人和切镜重置。眨眼只能作为回看线索 |
| 分割 | [Selfie Multiclass](https://ai.google.dev/edge/mediapipe/solutions/vision/image_segmenter) 与关键点共用运行时，实测 6 类 | face-skin 需与目标轮廓求交，扣除眼、眉、唇等区域。没有人物实例 ID，不能直接整图磨皮 |
| 匹配 | [OpenCV SFace](https://huggingface.co/opencv/face_recognition_sface) 可用现有 MediaPipe 依赖中的 OpenCV 推理。需按眼、鼻、嘴角五点对齐 | 128 维特征只在授权场景使用。须用同人和异人样例校准，拒绝模糊匹配。[InsightFace](https://github.com/deepinsight/insightface#license) 预训练权重有非商业研究限制，不作默认依赖 |
| 照片 | [Pillow](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html) 配合可选 [pillow-heif](https://pypi.org/project/pillow-heif/) 直接读写，保留原图尺寸。颜色变换前识别 ICC | 已验证 8 位合成图、透明 PNG 和带增益图的 P3 手机 HEIC 主图转 SDR。未验证宽色域与 HDR 交付、相册时间还原。禁止静默压低位深或覆盖原图 |

复用现有 FFmpeg 时间线和 NumPy，不另建照片引擎。现有模板跟踪适合有纹理小区域，无法可靠定位五官。先验证关键点约束的局部变形和保边处理，确认背景、眼镜、发丝和遮挡再提高强度。

## 环境与复现

```sh
python scripts/cutroom.py portrait-doctor
python scripts/cutroom.py portrait-doctor --models MODEL_DIRECTORY
python scripts/cutroom.py portrait-doctor --smoke --models MODEL_DIRECTORY
```

无需工程。默认做照片内存往返并列出已安装版本。追加 --smoke 后还在中文临时路径上测试实际文件读写。指定目录后按下表的文件名校验 SHA-256，再分别加载。命令不联网、不扫描用户目录、不创建人物档案。检查各项 status，missing 为依赖或文件缺失，failed 为校验或执行失败，review 为结果不符，not_requested 为未要求。建议使用隔离环境，避免多个 OpenCV 发行包争用 cv2。

| 文件与上游来源 | 字节 | SHA-256 |
| --- | ---: | --- |
| [face_landmarker.task](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task) | 3758596 | 64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff |
| [selfie_multiclass_256x256.tflite](https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite) | 16371837 | c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0 |
| [face_recognition_sface_2021dec.onnx](https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx) | 38696353 | 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79 |

权重共约 56.1 MiB，不含 Python 环境。SFace 与 Git LFS 指纹一致，目录许可 Apache 2.0。[MediaPipe 代码](https://github.com/google-ai-edge/mediapipe) 为 Apache 2.0，两个 Google 文件的指纹来自此次下载，独立权重许可仍需核清。暂不自动下载或再分发模型。Pillow 为 MIT-CMU，pillow-heif 包装层与 libheif、底层编解码器的授权分别检查。仓库不携带二进制依赖。

## 兼容性记录

Cloud Linux x86_64，Python 3.12.14，NumPy 2.3.5，[MediaPipe 1.4.0](https://pypi.org/project/mediapipe/1.4.0/)，[opencv-contrib-python 5.1.0.95](https://pypi.org/project/opencv-contrib-python/5.1.0.95/)，[Pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/)，[pillow-heif 1.9.0](https://pypi.org/project/pillow-heif/1.9.0/)。仅在临时目录补包。CPU 推理仍需加载 libGLESv2.so.2，使用匹配 Debian 13 的 libgles2 临时解包解决。HEIF 写入传序列化 EXIF 字节，避免传对象造成方向异常。

PyPI 文件清单含 Windows x64、macOS ARM64 构建。此版 OpenCV 的 ARM64 Mac 包要求 macOS 15+，旧系统须另验兼容版本。先在两台实机验证 CPU 路径、镜头耗时、内存和图像一致性，随后按实际后端评估 RTX 3060 与 M2 加速。构建存在不能证明整套依赖可安装或启用硬件加速。

## 分步验收

1. 4.5.1 能力诊断、平台约束、权重校验、可选依赖缺失时保持原有命令可用。
2. 4.5.2 单图与视频定位、分割、遮挡恢复、多人临时关联。用正侧脸、交叉、背光和无脸画面检查错配。
3. 4.5.3 仅指定人物建本地档案。支持首次对比校准、反馈调整、删除、手动迁移和偏好单独导出。偏好文件不得含照片、向量或可识别路径。
4. 4.5.4 纹理保留、局部修饰、五官和基础妆容。默认自然，保留更强参数。检查肤色、眉眼边缘、眼镜及背景直线。
   - 4.5.4.1 增加连续轮廓与下巴宽度、长度控制。检查侧脸透视、微笑时的嘴角和下颌弧度，拒绝不可靠轮廓。
5. 4.5.5 跨帧稳定、选片和构图。失跟暂停，切镜重置。避免同伴串脸、路人误修和表情误删。
6. 4.5.6 单图、批量、统一风格与逐张覆盖。独立输出，核对原片指纹、尺寸、色彩、方向和失败重试。
7. 4.5.7 Cloud 临时参考与偏好导入、数据隔离、双平台回归、最终文档。测试材料只在许可范围使用。

身材调整、生成式重建、RAW 显影、生成式消除与扩图、换背景、长期跨项目人物素材索引另列按需路线。

## 4.5.7 一次性工作流与设备验收

使用[临时参考与偏好导入](../references/portrait-session.md)处理获准的 Cloud 测试。长期档案和身份绑定只在明确指定的本地设备操作。视频当前生成独立 SDR 审片副本，完整时间线合成仍待接入。

在每台目标机的独立工作目录里，用实际选定的 Python 解释器执行上面的 --smoke 命令和以下回归。无需移动另一台机器的工程、私人参考或档案。

```sh
python -m unittest discover -s tests -v
```

| 环境 | 当前证据 | 仍需检查 |
| --- | --- | --- |
| Cloud Linux x86_64 | 八项离线诊断、临时参数、实拍参考、合成隔离与回归 | 不能据此确认目标机兼容性 |
| Windows 11 x64 | 已提供复现命令，未实测 | 中文及长路径、目录权限、占用中文件的重试、FFmpeg 编解码与模型加载 |
| MacBook Air M2 | 已提供复现命令，未实测 | 实际 macOS 版本与 ARM64 依赖、HEIC 方向和 ICC、内存压力、FFmpeg 与模型加载 |

photo_io 检查中文路径中的纯参数往返、调色导出、成品复用与目录隔离。video_io 用半秒合成视频验证源帧读取、恒帧率预览编码和首音轨合并。首次实机验收逐项记录 Python、架构、依赖、失败及跳过项。随后用获准样本复核侧脸、遮挡、多人交叉、下颌、肤质和背景。报告只留匿名结果。硬件加速与长片性能需单独测量。
