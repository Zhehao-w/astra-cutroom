# 人像分析

用于观察照片或单段视频内的面部位置、可见性和局部蒙版。执行前用 [portrait-doctor](../docs/PORTRAIT.md) 检查可选环境和模型。全程在用户指定的设备处理。只分析获准素材，Cloud 只在本次临时目录中使用。

```sh
python scripts/cutroom.py faces INPUT NEW_DIRECTORY --models MODEL_DIRECTORY
python scripts/cutroom.py faces INPUT OTHER_NEW_DIRECTORY --models MODEL_DIRECTORY --size 1280 --details
```

直接读取单个文件。输出目录必须尚不存在，放在仓库、原片目录和可迁移工程之外。默认长边 960，可设 320–2160，不放大。照片按 EXIF 旋正，视频由 FFmpeg 处理旋转和 HDR 分析副本，按解码帧时间记录。分析图不能当精修母版。

## 解读结果

- 以 summary.json 存在为完成标志。frames 为总帧数，visible 为有候选脸区的帧数，tracks 为临时轨迹数。同一人可能分为多段，多人也可能误关联，不能据此统计真实人数。
- frames.jsonl 每行对应一帧。frame 从 0 开始，time 是秒，size 是分析图宽高。cut 仅为亮度与颜色跳变线索。faces 为空时停止应用效果，不沿用上一帧蒙版。rejected 为皮肤区域为空而排除的候选数。
- 每个候选包含临时 track、box 左上及右下像素、landmarks 数量、coverage 和 review。coverage 是保留区域占脸部凸包的比例，不代表匹配概率。先检查眼眉、发际线、唇部、帽沿和侧脸，防止效果越界。
- new 表示新轨迹，continued 表示连续匹配，reacquired 表示短暂丢失后重新匹配。ambiguous 表示无法唯一归属，另开编号。position_only 只在单目标短时位置接近时使用，不更新匹配参照。review 为真时暂停自动套用，先复核。超过一秒失联或判断为切镜时重新编号。不要按编号跨文件绑定人物。
- --details 额外保存二维关键点和每张脸独立的灰度 PNG。白色为候选区域，已排除眼眉、唇、非面部区域和重叠部分。硬边蒙版需后续羽化和稳定处理。长视频逐帧输出占空间，按需使用。
- faces 命令的匹配向量仅留在进程内。长期绑定另见[档案手册](profiles.md)。默认报告仍含敏感的时间与位置，详细文件包含面部几何信息，不加入档案、日志、仓库或交付包。测试结束后按约定清理。

目前不执行美容、身份登记、自动删镜或改写时间线。全帧加重叠区域检测改善横竖长画幅边缘的小脸召回。遮挡、低清、相似人物或跨镜头运动仍要回看原片。

## 选片与构图线索

summary.json 的 sha256 和 limit 用于复核原片与分析尺寸。picks 按轨迹列出首次和末次可见时间、可见帧数、需复核帧数、疑似眨眼帧数及 best 候选。首尾之间可能有空档。候选从无需复核的帧中挑选，全部存疑时为空。

逐帧 cues 中，sharpness 是脸框缩到 96×96 后的拉普拉斯方差，受噪声和纹理影响。blink_hint 为双眼开合比例都较小，微笑或侧脸也可能触发。center 为相对画面的脸框中心，headroom 是脸框上沿相对画高的位置，不含发型。edge 提示距任一画边不足 4%。根据目标画幅复核裁切，尤其注意画边同伴。眨眼、贴边只降低候选排序，保留全部记录和表情。确认人物后可做[视频精修预览](video-retouch.md)。
