# 独立照片与批量导出

无需初始化视频工程。一个清单可放一张或多张照片。先按用户需求确认风格、选人、画幅和输出格式。使用原片作为输入。普通调色和裁切需要 Pillow，HEIC/HEIF 另需 pillow-heif，只有选中人物才需要人像依赖和本地模型。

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
