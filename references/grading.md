# 调色、参考匹配与成片复查

调色服务于当前镜头和叙事。素材本身已合适时保留原色。常规修正由 Astra 自行决定，只有风格差异大或会改变创作方向时，才在原有提案环节展示对比样帧。样帧不等于试剪许可。

## 先看原片，再做选择

1. 从各主要光线环境挑选代表画面。优先检查肤色、中性物体、天空和暗部纹理。先判断白平衡和曝光问题，区分有意的环境光与拍摄偏差。
2. 用 color 查看原片、亮度分布与色彩方向。参考图或视频可作为已扫描素材。选取光照、景别、肤色比例接近的参考帧，记录借鉴的手法。只用作参考的素材在 observation 标明用途，不排入时间线。
3. 跨镜头先校正各自的曝光与白平衡，再用场景层统一视觉。遇到截然不同的主题色，不盲目拉齐统计量。自定一个或多个候选样式，按需展示相同源时刻的对比。
4. 方案确认后在清单中编排渐变。跳切、闪白、昼夜转换可能需要保留色差。检查前后运动与肤色，必要时降低强度、调整色相或拆分场景。
5. 对实际渲染的预览和成片执行 color-check。检查提示帧、前后连续片段以及字幕。出现不合意的偏色时修改原参数，重新渲染和复查。保留原清单摘要与修改理由。若试剪参数变化，重新核对试剪许可。

## 查看样帧与参考

以下命令从仓库根目录执行。替换工程、路径与素材 ID。at 为源秒数，静态图片用 0。time 为样帧要模拟的成片秒数。

```text
python scripts/cutroom.py -p "../工程" color ID --at 0.8
python scripts/cutroom.py -p "../工程" color ID --at 0.8 --reference 另一ID --reference-at 0 --look "../暖调.json" --look "../冷调.json" --time 2
python scripts/cutroom.py -p "../工程" color-check 渲染ID
python scripts/cutroom.py -p "../工程" color-check 渲染ID --at 0.8 --at 2.5
```

color 将原样帧与每个独立候选的 PNG、RGB 直方图、亮度波形图、矢量示波器和报告存入工程 .cutroom/looks。不同 --look 是互相独立的候选，每个文件内部的层依次叠加。样帧最长边为 960，按单一源画面处理，不能替代实际合成、转场与压缩后的复查。指标使用缩小后的显示 RGB 样本，0–1 归一化。near_black 和 near_white 统计接近两端的像素比例。与基准相比占比增加超过两个百分点时提示复核。

--reference 另生成 suggested.json。它以通道均值、带正则项的标准差比例计算受限增益与偏移，初始强度 0.6。检查 remaining_delta 并回看实际图像。参考色来自天空而原片以人脸为主时，直接套用可能造成明显偏色。

color-check 的 ID 来自 render 返回值或 status.renders 的键，支持唯一前缀。默认采样首、中、尾及活动方案各画面进出点相邻帧。指定 --at 时只看指定位置。报告给出抽样图和相邻差值。中位亮度差超过 0.2、单通道均值差超过 0.25 或画面近黑、近白超过 10% 时会提示。阈值只用于定位，不用于自动否决创意。全片连续性仍由 Astra 看片判断。

## 四层与时间

把以下字段合并进[清单](timeline.md)，使用同一工程完整 ID。顺序固定为素材、镜头、场景、全片。同一层数组按顺序执行。全片层逐画面生效，之后才叠字幕。不要把相同风格重复加载到多个层级。

```json
{
  "revision": 1, "width": 1280, "height": 720, "fps": 30,
  "beats": [0.25, 1.5],
  "asset_grades": {"完整ID": [{"exposure": 0.15, "tint": -0.04}]},
  "clips": [
    {"id": "hill", "asset": "完整ID", "start": 0, "duration": 2, "scene": "dusk",
     "grade": [{"shadows": 0.12, "highlights": -0.2}]}
  ],
  "scene_grades": {"dusk": [{"temperature": 0.28, "skin": 0.8}]},
  "grade": [
    {"fade": 0.15, "glow": 0.08,
     "keys": [[{"clip": "hill", "source": 0.1}, 0], [{"beat": 1}, 0.8]]}
  ]
}
```

keys 是 2–64 个严格递增的 [时间, 强度] 对。时间可以是成片秒数、节拍、镜头边界、源时刻及偏移。相邻值线性插值，首尾外保持端值。实际强度等于 mix × 关键帧强度 × 蒙版权重。要让不同参数独立变化，拆到不同层。样帧预设没有完整时间线，只能使用数字时点。

## 预设与参数

下例是可直接保存为暖调.json 的预设数组。复用时把数组放入任一 grade 位置。建议保留适用光照、参考来源和已知限制的说明。局部预设允许逐工程改动。

```json
[
  {"temperature": 0.18, "skin": 0.8, "vibrance": 0.08,
   "curves": {"rgb": [[0, 0.02], [0.5, 0.52], [1, 0.98]]},
   "hsl": [{"hue": 215, "width": 38, "saturation": 0.85, "shift": -4}]},
  {"exposure": -0.25, "mask": {"shape": "ellipse", "width": 0.9, "height": 0.85,
    "feather": 0.4, "invert": true}}
]
```

| 字段 | 范围与含义 |
| --- | --- |
| exposure | −5 至 5 档，按 BT.709 传递函数近似线性曝光 |
| temperature、tint | 各 −1 至 1，正值偏暖、偏洋红。相对通道平衡，无绝对色温标定 |
| gains、lift | RGB 三元数组，增益 0–4，偏移 −1 至 1 |
| shadows、highlights | −1 至 1，分别偏重暗部与亮部 |
| contrast、gamma、saturation、vibrance | 对比度和饱和度 0–3，gamma 0.2–5，自然饱和度 −1 至 1 |
| curves | rgb 总曲线和 r、g、b 单通道，2–64 个归一化 [x,y] 点，x 从 0 严格增至 1，线性插值 |
| hsl | hue 为 0–360°，width 为 1–180° 半宽，shift 为 ±180°，saturation 为 0–3 倍，lightness 为 ±1。多个色带可叠加 |
| skin | 0–1。按暖色色相和饱和度减弱本层点变换，也可能保护木材等类似颜色。不会识别人脸，也不会撤销已应用的外部 LUT |
| fade、glow、grain | 0–1。抬黑压白、模糊滤色辉光、确定性种子的纹理噪声。取样时重点看高光与噪点 |
| mask | ellipse、box 或水平方向 linear。x、y 为归一化中心，width 必填、height 默认 1，范围 0.001–2。feather 为 0.001–1，linear 使用整个宽度渐变。invert 反选。以单个画面为坐标系。可用 [motion](effects.md) 跟踪中心 |
| mix | 0–1，默认 1。设为 0 可旁路本层效果 |

## LUT

```text
python scripts/cutroom.py -p "../工程" lut-create "../单层参数.json" --size 33
python scripts/cutroom.py -p "../工程" lut-import "../自有风格.cube"
```

lut-create 输入为单个 JSON 对象，例如 `{"temperature":0.15,"contrast":1.06}`。可选 17、33、65。导出可复用的颜色映射，保留原 JSON 便于继续修改。蒙版、时间、颗粒、辉光和外部 LUT 不能烘焙到此单层。

lut-import 支持 2–65 阶、标准 0–1 输入域、RGB 红通道最快变化的 3D CUBE，最多 32 MiB。确认来源和使用条件。两命令都返回文件和摘要。将 `{"lut":"完整摘要","mix":0.5}` 放入层数组。原件留在原处，工程 .cutroom/luts 保存内容寻址副本，不属于可清缓存。跨工程先导入文件再引用本工程返回的摘要。

当前支持已映射到 SDR 的创意 LUT。Log 还原、HDR 成片和动态主体蒙版均未加入本阶段。
