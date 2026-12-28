# 独立照片与批量导出

无需初始化视频工程。一个清单可放一张或多张照片。先按用户需求确认风格、选人、画幅和输出格式。使用原片作为输入。显式选区替换、导入生成结果和扩展画面见[局部合成手册](photo-patches.md)。普通调色和裁切需要 Pillow，HEIC/HEIF 另需 pillow-heif，启用 edit 需 NumPy 和 OpenCV，只有选中人物才需要人像模型。

```sh
python scripts/cutroom.py photos plan.json NEW_OUTPUT
python scripts/cutroom.py photos plan.json NEW_OUTPUT --models MODEL_DIRECTORY
```

例如对两张图共用色调，单独修正第二张的曝光和构图。source 相对于清单所在目录，也可以是绝对路径。id 在同一批内唯一，使用 1–64 个英文字母、数字、下划线或短横线。

```json
{
  "defaults": {
    "format": "jpg",
    "quality": 95,
    "grade": {"temperature": 0.06, "exposure": 0.12, "skin": 0.5}
  },
  "items": [
    {"id": "lake", "source": "lake.jpg"},
    {"id": "hill", "source": "hill.png", "grade": {"exposure": 0},
     "crop": [120, 40, 1200, 1390], "format": "png"}
  ]
}
```

## 调色和选人

- grade 使用[调色参数](grading.md)的单层逐像素调整，支持曝光、色温、色调、阴影、高光、伽马、对比度、饱和度、自然饱和度、褪色、肤色保护、曲线、HSL、gains、lift 和 mix。不接受时序、蒙版、外部 LUT、辉光或颗粒。用 mix 设 0 可关闭该张调色。
- grade 和 controls 在各自第一层按字段覆盖。某张设置 curves 会替代整组默认曲线。crop 使用旋正后原尺寸像素，左上包含、右下不含。省略时保持原尺寸，设置 null 可取消默认裁切。
- 人像用[静态精修](retouch.md)先看图。确认后将 retouch 输出中 selection 的四个字段 faces、boxes、sha256、size 合并进对应的 item。将选中档位的 controls 放在 defaults 或该 item 中。size 是分析长边上限，不限制交付尺寸。每张单独选人，不能横跨照片复用编号。没有 faces 时仅调色和裁切，默认人像参数不会自动套到路人身上。
- 按原分析尺寸重新核对人脸位置。源文件变化、脸框不匹配、重叠或存疑时停止该张处理。位置核对不能证明身份。原尺寸下纹理与缩略预览可能略有差异，检查皮肤、眼眉、发丝、下颌和同伴。

## 色彩与隐私

输入支持单张 JPEG、PNG、WebP、HEIC/HEIF。使用 8 位 SDR，RGB ICC 转 sRGB，无 ICC 按 sRGB 解读。检测到 HEIF 辅助增益图会暂停该张，明确接受使用 SDR 主图后设置 sdr 为 true。高位深、动态图和不支持的模式需另行处理。不能据此保证识别所有厂商 HDR 格式。

输出 format 可选 png（默认）、jpg、heic。后两者的 quality 为 1–100。透明图仅允许 PNG。只带 sRGB 配置，去除原 EXIF、拍摄时间、GPS、XMP 和辅助图层。交付前确认相册排序需求。输出为独立副本，保留原件。

## 重试与局部修改

输出放在仓库和可迁移工程之外。报告中 created 表示新版本，reused 表示原片、参数与已有成品指纹均匹配，failed 附失败原因。任一单项失败时，其余继续，命令返回 1。清单结构或重复 id 错误会在开始导出前拒绝。

保持 id、输入路径与输出目录不变，修正失败项或调整单张后重跑同一命令。可用只包含该张的清单，保留对应 defaults。不同版本独立存放，损坏的旧文件不会被覆盖。按最新报告中的 file 选择成品。只交付图片，保留报告和 receipt.json 供本地重试。清单、分析和报告可能含私人路径与脸框，按授权处理。

## Phase 7.1 精修配方

新清单增加 `edit`（可为空对象）启用 NumPy、OpenCV 和 Pillow。沿用 photos 命令，不需要视频工程。原先没有 edit 的配方保留旧的曝光换算和色表。defaults.edit 由单张的 edit 整组替换。先看旋正的原图，确认是否已经做过镜头校正。

下面的数值仅示范一张 4032 × 3024 照片，不是统一风格。

```json
{
  "items": [{
    "id": "lake", "source": "lake.jpg",
    "grade": {"exposure": 0.2, "whites": -0.12, "vibrance": 0.1},
    "edit": {
      "detail": {"chroma": 0.35, "luma": 0.12, "sharpen": 0.25, "threshold": 4},
      "layers": [
        {"mask": {"linear": [0,1200,0,0]}, "grade": {"highlights": -0.35}},
        {"mask": {"ellipse": [202,360,218,376], "feather": 3}, "heal": 3}
      ],
      "geometry": {"rotate": -1.2, "aspect": [4,3], "anchor": [0.5,0.45]},
      "review": [[480,600,920,1000]]
    }
  }]
}
```

### 处理顺序与坐标

1. EXIF 旋正、ICC 转换、按已核验的 faces 精修。可在单张 item 放 `"people":{"1":{"controls":{"smooth":0.2},"shine":0.3}}`，仅对选中编号覆盖通用 controls。shine 在 0–1 内压低皮肤亮部。先保留真实肤质、痣与表情，按需使用 edit.protect 蒙版恢复美颜前局部，随后仍参与全局调色。对轮廓调整通过同源局部图核对下巴、发际和背景直线。
2. edit.neutral 指向中性灰采样框。edit.reference 为普通 SDR 参考图路径，match 取 0–1，默认 0.35。仅以缩略图的线性 RGB 均值估计曝光和色偏，各步增益限于 0.5–2，构图差异大时手动调色。grade 使用 sRGB 线性光曝光，增益、曲线等在浮点计算后按层落到 8 位。除原参数外，blacks、whites 取 -1 至 1，split.shadows 和 split.highlights 各为三个 -0.5 至 0.5 的 RGB 偏移。mix 同时影响中性灰和参考匹配。edit.cube 可接归一化 SDR .cube 文件，尺寸 2–65。路径均相对清单。
3. edit.detail 可分别指定 luma、chroma 双边降噪和 dehaze 去雾（0–1），texture、clarity（-1 至 1），sharpen（0–3）、radius（0.3–8 像素）及 threshold（0–255）。去雾假设中性雾色，逆光和天空先小范围试。降噪、锐化按交付像素检查毛发、噪点与光晕。
4. edit.layers 按顺序处理，每层给 mask 和至少一项 heal、grade、detail，可加 opacity（0–1）。heal 用附近像素填补小尘点，半径 1–20 像素。大片缺失、复杂纹理不要直接套用。每层只在蒙版内写回。
5. edit.geometry 可用 corners 给出从左上开始顺时针的四个源像素点，按对边平均长度拉正。radial 为 -0.25 至 0.25 的手动径向系数，按中心到角点距离归一化，正值从更靠外的位置取样。rotate 为逆时针角度（±360），自动居中裁掉无效边缘。合并一次双线性采样，再按 flip 水平或垂直翻转（horizontal 或 vertical）。aspect 给宽高比，anchor 给两个 0–1 的剩余空间分配比例，默认居中。最后才执行 item.crop，此时坐标在已变换图上。无镜头数据库，不自动推断相机参数。
6. edit.review 为最多 8 个最终成图坐标框。空数组也会输出 review-0.png 总览，其他编号为原像素局部。左边是相同构图的原片，右边是编码前的精修。receipt.json 的 luma 记录黑白端点像素数。检查最终编码文件，特别是 JPEG 和 HEIC。清单、蒙版、对比图和报告留在私人工作目录。

### 蒙版

使用旋正后、构图前的像素坐标。像素框均为左上含、右下不含。每个对象选一个形状，另可设置 invert 布尔值和向内羽化 feather 像素。组合示例为 `{"subtract":[{"box":[10,10,500,500]},{"ellipse":[90,90,240,260]}],"feather":8}`。

- box、ellipse、radial 使用矩形框，radial 从中心向边缘减弱。linear 用四个值指定从零到满强度的起终点。polygon 为至少三个 [x,y] 点。
- png 指向同尺寸 8 位灰度 PNG，白色使用、黑色保护。luma 为 0–255 亮度上下限。color 为 [R,G,B,容差]，按当前层输入的 RGB 距离衰减，容差 1–442。
- union、intersect、subtract 为两个以上蒙版的数组，分别取最大、最小和依次扣减。外部文件内容变化或对比图损坏会触发新版本。
