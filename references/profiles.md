# 本地人物档案与美颜校准

4.5.3 负责选择、确认、保存和复用参数。preview 与 plan 目前只列出数值候选，用 [retouch](retouch.md) 将候选渲染为实际对比图。不要把数值候选说成已试妆，也不要仅凭推荐值写入长期偏好。

## 选用路径

- 只做本次调整或 Cloud 临时测试，使用[临时模式](portrait-session.md)及纯参数检查。reference 返回绑定令牌，仅供本地登记前核对。无需创建档案。一次性同意测试素材不能作为保存匹配特征的授权。
- 用户明确指定要长期记住的人物时，才在用户自己的本地设备创建档案。可以只记参数。绑定特征须单独明确指定人物和参考照片，不对路人和同伴自动建档。
- 看用户给的风格说明、满意照片或原图与精修对照。Astra 结合场景提出参数。先展示差异，按用户选择确认。已校准后常规镜头自主调整，明显改变五官、光线特殊或匹配不确定时再回看。临时修改不覆盖长期偏好。

## 参数文件与临时试算

示例保存为 look.json。数值仅演示格式。缺省项在首次校准时不启用，后续提交局部参数时继承已确认的其余值。设 0 可关闭对应效果。

```json
{
  "format": "cutroom-look-v1",
  "controls": {"smooth": 0.2, "light": 0.05, "warmth": -0.04, "teeth": 0.08}
}
```

| 字段 | 范围与方向 |
| --- | --- |
| smooth、blemish、under_eye、teeth | 0–1，磨皮、瑕疵淡化、眼下修饰、牙齿提亮 |
| light、warmth | −1 至 1，负值压暗或偏冷，正值提亮或偏暖 |
| deyellow、rosy | 0–1，减轻黄气、增加全脸血色。blush 单独作用于两颊 |
| radiance、evenness | 0–1，提亮中间调并保护高光、减轻局部色斑和明暗不均并保留细纹 |
| eyes、jaw、nose | −1 至 1，正值分别放大眼部、收窄下颌、收窄鼻翼 |
| jaw_angle、cheek、chin_width | −1 至 1，正值分别收窄下颌角区域、脸颊、下巴两侧 |
| chin_length | −1 至 1，正值拉长下巴，负值缩短 |
| lips、blush、brows | 0–1，唇色、腮红、眉毛增强 |

```sh
python scripts/cutroom.py profile check look.json
python scripts/cutroom.py profile preview look.json
```

check 只接受固定格式和数值白名单。preview 给出较轻、提议、较强三档候选，裁到合法范围，重复组合合并。Astra 可自行重写提案。处理 Cloud 任务时不要把完整档案当作参数传来，也不要用包含人名的文件名。

## 本地校准

VAULT 使用个人设备上的新目录，位于仓库、剪辑工程与自动同步目录之外。命令中的 P 是用户指定的本地代号。以下示例按需执行，CHOICE 必须替换成用户实际选定的候选标识。

```sh
python scripts/cutroom.py profile --vault VAULT init
python scripts/cutroom.py profile --vault VAULT create P
python scripts/cutroom.py profile --vault VAULT plan P --look look.json
python scripts/cutroom.py profile --vault VAULT confirm P CHOICE --look look.json
python scripts/cutroom.py profile --vault VAULT show P
python scripts/cutroom.py profile --vault VAULT show P --look temporary.json
python scripts/cutroom.py profile --vault VAULT export P neutral.json
```

plan 不写入。confirm 重新计算候选，绑定档案、修订号、场景和本次输入，修改提案后需再次 plan。后续反馈只需提供变化项。show 的 --look 仅本次覆盖。plan、confirm、show、export 均可追加 --scene night 等场景名。场景首次从 default 继承，保存后独立，未命中时回退 default。没有确认过的值不能导出。export 以新文件写出当前参数，不含人物名、场景名、图像、向量、路径、选择标识和历史。

## 对照参考与可选匹配

先按[人像手册](faces.md)检查环境。命令使用照片的已旋正分析图，长边最多 1600，面部编号从 1 开始，按候选框左边界排序。按输出的 size、box 核对人物，不能直接借用其他尺寸的编号。没有可靠目标时更换样本。

```sh
python scripts/cutroom.py profile reference original.heic --models MODELS --face 1
python scripts/cutroom.py profile reference original.heic --models MODELS --face 1 --after edited.jpg --after-face 1
```

报告提供脸部保护蒙版内 RGB 均值和像素平均通道值的标准差。成对输入同时给出精修版减原版的变化量。仅同构图、同照明、同色彩空间时考虑这些差值。曝光、妆容、表情和编码均可能影响结果。不得把差值直接解释成磨皮或形变强度。不同人物的风格参考由 Astra 手动拆解，不强行匹配。参考令牌和位置也是私人信息。

```sh
python scripts/cutroom.py profile --vault VAULT attach P original.heic --face 1 --models MODELS --consent TOKEN
python scripts/cutroom.py profile --vault VAULT match another.jpg --face 1 --models MODELS
python scripts/cutroom.py profile --vault VAULT list
```

TOKEN 取自 reference，绑定具体原片、所选人物位置和匹配模型。令牌用于检查所选对象，不能替代本人授权。attach 保存单个归一化特征，不复制原图。match 仅对所选照片中的指定脸返回候选或不确定状态，不自动套用。相似度低于 0.62 或前两位相差不足 0.08 时分别返回 unknown 或 ambiguous。阈值是待校准的工程初值，不是身份验证结果。视频中的轨迹 ID 仍只在该段内有效。

## 删除和迁移

以下命令仅在明确要求解绑或删除时执行。detach 删除匹配特征，保留所有已确认参数。delete 删除整个指定档案。二者都要重复代号。

```sh
python scripts/cutroom.py profile --vault VAULT detach P --confirm P
python scripts/cutroom.py profile --vault VAULT delete P --confirm P
```

档案以 portraits.private.json 存储，采用目录锁与原子替换，未自行加密。使用仅本人可访问的加密磁盘或账户目录，在 Windows 核实 ACL。完整迁移时关闭两端写入，通过私密通道把目录复制到目标设备的新位置，核对文件校验和，运行 list 与 show 验证。保持同版模型，不合并或覆盖已有档案。迁移副本和备份需分别管理，删除不清除其他设备副本。不要将档案放进 Git、候选素材或交付包。
