# 局部预设、偏好和经验

使用工程外的本地[共享库](resources.md)。首次保存可指定尚不存在的目录。示例中的工程、文件和 ID 按实际替换。先看本次素材和要求，按需查库。没有相关积累时直接继续创作。

## 只复用选中的参数

例如工程甲里远处的音响经过低通处理。先写说明 wall.json，说明里不用原片路径、人物或原话。

```json
{"kind":"preset","name":"隔墙声","source":"合成音响实验","advice":"转到门外时压暗音乐","avoid":"需要听清歌词时"}
```

```text
python scripts/cutroom.py -p "../甲" craft --library "../库" capture wall.json --timeline 时间线摘要 --clip music --fields mix
python scripts/cutroom.py craft --library "../库" search 隔墙 --kind preset
python scripts/cutroom.py craft --library "../库" show 预设ID
python scripts/cutroom.py -p "../乙" craft --library "../库" apply 预设ID draft.json next.json --clip radio
python scripts/cutroom.py -p "../乙" validate next.json
```

capture 从工程已记录的时间线取值，使用 render 返回的 timeline。save 和 capture 可加 `--technique 手法ID` 关联同库的[参考手法](techniques.md)。也可直接写带 style 的文件，用 save 保存，例如字幕样式。

```json
{"kind":"preset","name":"浅暖字幕","source":"字幕试排","advice":"暗背景短句","style":{"size":0.07,"color":"FFF0DA","y":0.8}}
```

- 字幕可选 size、y、color。媒体可选 fade_in、fade_out、brightness、contrast、saturation、gain、grade、mix、picture、motion、zoom。按顶层字段提取。工程 LUT、调色时间关键帧、duck 触发片段、原文、字体资产、素材和剪点不可迁移。遇到工程引用时可另写只含通用参数的 style。
- apply 只写新文件。预设补缺，目标已有设置优先。显式加 `--override patch.json` 时本次补丁优先级最高，例如 `{"mix":{"lowpass":700}}`。对象逐项合并，数组整组替换。类型不符、版本不合、无变化或文件已存在都会拒绝。
- 查看返回的片段、变化和前后摘要。保留原草稿以便回退。照常确认方案、预览和[审片修订](workflow.md)，修改已有预览时用 revise 限定范围。已写入的参数独立于库，撤销库记录不会回写旧工程。

## 本次要求与长期偏好

本次反馈默认只改当前工程。用户明确同意以后也这样做时，才保存 preference 并传 --confirm。scene 省略时全局适用，指定时精确匹配。为同一意图沿用相同的 name。

```json
{"kind":"preference","name":"背景音乐","scene":"对白","source":"用户确认","advice":"保留现场声，音乐轻些"}
```

```text
python scripts/cutroom.py craft --library "../库" save preference.json --confirm
python scripts/cutroom.py craft --library "../库" resolve --scene 对白 --current current.json
python scripts/cutroom.py craft --library "../库" save updated.json --previous 当前ID --confirm
python scripts/cutroom.py craft --library "../库" undo 新ID
python scripts/cutroom.py craft --library "../库" search --history
```

current.json 用名称映射本次意见，如 `{"背景音乐":"这次保留强鼓点","字幕":null}`。null 临时忽略该偏好。resolve 依次采用全局、场景、本次要求，仅读取建议。Astra 再判断不同名称之间的冲突。更新时保留类型、场景和名称，指定当前版本。undo 恢复上一版或停用首版，历史仍可查看。

## 从反馈提炼经验

创意经验用 creative，技术经验用 technical。记录来源、适用方式和例外，不要把单次审片通过解读为长期偏好。例子 lesson.json 如下。

```json
{"kind":"creative","name":"声音先行","source":"试听对照","advice":"先听到下一幕的声音，再切画面","avoid":"必须保密的揭晓镜头"}
```

```text
python scripts/cutroom.py -p "../甲" craft --library "../库" save lesson.json --review 渲染ID
python scripts/cutroom.py craft --library "../库" search 先行 --kind creative
```

--review 可选，只关联该次渲染最新审片结论的摘要，不复制评语。经验供检索，不能自动变成偏好。手写说明会原样保存，先去除私人信息。人物校准仍遵守[档案手册](profiles.md)。
