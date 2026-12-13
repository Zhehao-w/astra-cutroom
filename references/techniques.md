# 从参考到自己的剪法

参考可以是一支完整短片、一段录音、一张截图、B 站链接、一个梗或一句灵感。先区分用户想借鉴的感受和明确要求保留的元素。只在本次任务里试想的做法可直接写进方案，值得以后复用又允许保留的手法再存库。已有手法不能凌驾于本次需求、素材事实或确认范围。

## 看懂参考

1. 把参考原件放在候选目录之外。已有[资源库](resources.md)条目可用 resource locate 校验本机路径。仅参考素材无需 resource use。只有链接时先确认能否访问，按需查看原始发布语境。无法观看时只记录用户说明，不凭标题编造镜头、台词或时间码。
2. 局部拆解优先围绕关键变化前后。分别检查动作、构图、视线、镜头长度、声音先后、字幕出场和观众到此刻知道的信息。区分发生了什么、可能为什么有效、放到当前素材会失去什么。
3. 中文互联网梗先看原语境和观众是否熟悉。可以只借铺垫与反差、停顿、错位音效或回扣，设计本片自己的包袱。检查是否抢对白、是否依赖外部知识、是否让人物尴尬。没必要时不用。保留过时或不合适的情形，避免反复套用。

```sh
python scripts/cutroom.py reference analyze INPUT NEW_EVIDENCE --start 4 --end 12 --count 9
python scripts/cutroom.py reference analyze INPUT DETAIL --start 6.2 --end 7.4 --count 12 --threshold 0.2
```

默认分析全长。时间单位为原片秒。输出到新目录。按实际轨道生成 sheet.jpg 联系表和 listen.wav 单声道试听文件。对照 evidence.json 的 sheet.requested_seconds 查看采样时刻。短片可先粗看，动作峰值和转场要再看连续原片。选择范围前已有的声音不能按范围起点认定为新事件。

| 字段 | 解读 |
| --- | --- |
| cut_hints | 低分辨率画面突变时刻。threshold 默认 0.3，取值在 0 和 1 之间。调低可增加候选，也可能把闪光或快速运动算进去 |
| spans、median_span | 分析边界与候选切点之间的间隔和中位数。首尾可能是局部镜头，不能直接当成全片平均节奏 |
| attack_hints | 20 毫秒窗口的音量突增。只提示回听位置，不能由此推断节拍、音源或对白 |
| sync_hints | 每个候选切点半秒内最近的声音起点。audio_minus_cut 为负表示声音较早出现。先听清声音是否真的属于下一镜 |

静帧只生成画面证据。纯音频没有切点。联系表和试听文件属于临时分析材料，自动标记以避免被工程扫描。原件与旧副本仍需分开放置。reference analyze 不联网，不改工程。

## 存一条可迁移的手法

以下是虚构的示意记录。使用时改成实际观察，避免把私人姓名、原话、敏感信息和本机路径写入可复用字段。

```json
{
  "basis": "media",
  "origin": "获准参考 A",
  "title": "让观众先听到下一处空间",
  "context": "场景将变，上一镜的动作已经落定",
  "observations": [
    {"start": 6.2, "end": 7.4, "text": "室内仍在画面中时先听到雨声，随后切到湿路面。"}
  ],
  "technique": "先引入下一镜的独特环境声，再揭示声源。",
  "avoid": "不要覆盖句尾信息，也不要暗示原本不存在的事件。",
  "tags": ["声音先行", "转场", "J-cut"],
  "parameters": {"lead_seconds": 0.18}
}
```

```sh
python scripts/cutroom.py reference save card.json --analysis NEW_EVIDENCE --library LIB
python scripts/cutroom.py reference search "转场 J-cut" --library LIB
python scripts/cutroom.py reference show ID --library LIB
```

- LIB 可与资源库共用，首次保存也可使用新目录。media 需要对应的分析目录，观察区间必须位于已分析的范围内。静帧可用起止均为零。卡片绑定原片与报告指纹，不收录原片、抽帧和试听文件。
- link 用不带查询串、凭据和片段的公开页面作 origin，idea 用简短来源说明。两者都省略 --analysis，观察可只写 text。保存链接不会自动访问或验证页面。用户转述应标明来源。
- tags 和 parameters 可选。参数为有单位说明的数值线索，只在 Astra 判断适用时参考。修改内容后再保存生成新 ID，旧版继续可查。同内容复用同一 ID。search 在标题、来源、语境、手法、标签和 ID 中匹配全部词。show 可用唯一前缀回看原始依据。

## 迁移到本次提案

在普通提案中按需追加以下字段。note 必须是当前素材的 observation ID。adapt 说明准备如何调整，reason 给出与当前画面或声音的关系。不能拿参考观察代替本片素材证据。

```json
{
  "techniques": [
    {
      "id": "CARD_ID",
      "note": "CURRENT_OBSERVATION_ID",
      "adapt": "保留上一镜关门声的尾音，再提前一点引入下一镜站台的报站声。",
      "reason": "门合上后有短暂停顿，能自然带出车站，也不会遮住人声。"
    }
  ]
}
```

```sh
python scripts/cutroom.py -p PROJECT propose proposal.json --library LIB
python scripts/cutroom.py -p PROJECT review
```

工程只带走手法 ID、标题、通用做法和本次调整依据。完整来源、上下文、参考观察与参数在独立库中。提案和工程包会包含上述摘要，写入前检查内容。原片使用权单独按[资源手册](resources.md)核对。此步骤不自动建时间线、不更改偏好、不授予剪辑许可。展示提案，等用户确认后再按当前素材重新编排并审片。
