# 训练日志和周计划

以下路径相对于 `/api/v1`。使用用户 Bearer 令牌并按应用要求完成健康数据授权。所有日期按北京时间，格式为 `YYYY-MM-DD`，年份从 1900 起。请求体为 JSON 对象，响应包装为 `{"code":0,"message":"success","data":...}`。下文只展示 `data` 或请求体。

| 方法与路径 | 成功状态 | 返回内容 |
| --- | --- | --- |
| POST /fitness/workouts | 201 | 新建的一场完整训练 |
| PUT /fitness/workouts/{id} | 200 | 替换后的完整训练 |
| DELETE /fitness/workouts/{id} | 200 | `{"id":12}` |
| GET /fitness/workouts | 200 | 分页明细和全区间汇总 |
| GET /fitness/plans?date=2026-08-17 | 200 | 指定日生效的整周计划 |
| PUT /fitness/plans | 200 | 从今天起生效的整周计划 |

参数错误返回 HTTP 400、业务码 40001。未登录为 401/40101，管理员身份为 403/40301，缺少必需的健康授权为 403/40303。修改或删除他人及不存在的记录均为 404/40401。数据库完整性冲突为 409/40901。失败时 `data` 为 `null`。

## 记录训练

POST 和 PUT 使用相同的请求体。只发送已完成组，未完成的动作整项省略。允许同日多场，每次 POST 都会新增一场。PUT 全量替换，省略的可选字段恢复默认值。服务端从身份读取用户，按请求的体重、时长、强度和动作重新计算全部统计值。

```json
{
  "date": "2026-08-17",
  "name": "上肢训练",
  "weight_kg": 70,
  "duration_min": 60,
  "intensity": "general",
  "note": "四组",
  "exercises": [
    {
      "name": "哑铃卧推",
      "mode": "per_side",
      "equipment": "哑铃",
      "sets": [
        {"weight_kg": 40, "reps": 8, "rest_seconds": 90, "rpe": 7.5, "note": "第一组"},
        {"weight_kg": 40, "reps": 8},
        {"weight_kg": 40, "reps": 8},
        {"weight_kg": 40, "reps": 8}
      ]
    }
  ]
}
```

保存后返回上述字段，另含 `id` 和计算结果。本例为 `volume_kg=2560`、`sets_count=4`、`met=3.5`、`gross_kcal=245`、`active_kcal=175`。未填写的 `distance_km` 返回 `null`，训练 `note` 默认空串。训练体重与热量随该场保存，修改档案、体测、减重目标或周计划均不会改写历史训练。

数值使用有限 JSON 数字，拒绝布尔值和数字字符串。文本去除首尾空白。下列范围含端点。

| 字段 | 规则 |
| --- | --- |
| date | 必填，不晚于今天 |
| name | 训练、动作、计划名称均为 1–100 字符，支持自定义动作 |
| weight_kg、duration_min | 训练时体重 20–300 kg，最多两位小数。整场时长为 1–1440 整数分钟 |
| intensity | 必填，取下方 MET 表中的值 |
| distance_km、note | 可选，距离 0–5000 km，最多三位小数。训练备注最多 500 字符 |
| exercises | 必填，最多 50 个动作，每场最多 200 组。walk、run、cycle、swim 可传空数组，其余至少一个动作 |
| 动作 | 必填 name、mode、sets。equipment 可选，最多 100 字符。每个动作 1–100 组 |
| 组 weight_kg、reps | 必填，负重 0–2000 kg，最多两位小数。次数为 1–10000 的整数，timed 可填 0 |
| 组 seconds、rest_seconds | 整数秒，范围 0–86400。timed 必填正数 seconds，其他情况可省略 |
| 组 rpe、note | 可选，RPE 为 1–10，最多一位小数。组备注最多 200 字符 |

每个组只计一次 `sets_count`。容量为各组下表结果之和。

| mode | 每组容量（kg） |
| --- | --- |
| per_side | 每侧重量 × 2 × 次数，双侧同时完成。本例为 40 × 2 × 8 × 4 = 2560 |
| total | 已合计重量 × 次数 |
| single | 一侧重量 × 次数，换侧另记一组 |
| bodyweight | 额外负重 × 次数，徒手填 0 |
| assisted、timed | 0，保留辅助重量或时长明细 |

## 查询与动作统计

`GET /fitness/workouts?start_date=2026-08-01&end_date=2026-08-17&exercise=哑铃卧推&page=1&page_size=50`

- 日期区间含首尾，共 1–366 天。默认结束日为今天，开始日为结束日前 29 天。按训练日降序，同日按 id 降序。page 默认 1，最大 10000000。page_size 默认 50，范围 1–100。
- 不筛选时省略 exercise。传入时需对名称进行 URL 编码，去首尾空白后区分大小写精确匹配，空串报错。每场只返回同名动作，容量和组数只计算这些动作。时长与热量保留整场数值，同一场匹配多次也只累计一次。**编辑前请读取未筛选的完整记录**，避免全量替换时丢失其他动作。
- `items` 为当页训练数组，格式与保存结果一致。`total` 为全部匹配场次。下例展示第二页空页，汇总仍覆盖全区间。传入 exercise 才返回 `digest`，按日期升序聚合有匹配训练的日期。

```json
{
  "items": [],
  "total": 1,
  "summary": {"volume_kg": 2560, "sets_count": 4, "duration_min": 60, "active_kcal": 175, "gross_kcal": 245, "count": 1},
  "digest": [{"date": "2026-08-17", "volume_kg": 2560, "sets_count": 4, "count": 1}]
}
```

## 周计划

GET 的 date 默认今天，取生效日不晚于查询日期的最新整周快照。首次保存前返回 `{"items":[]}`。PUT 提交整周，按 weekday 升序返回同样结构。

```json
{"items":[{"weekday":1,"name":"核心","exercises":[{"name":"平板支撑","mode":"timed","sets":[{"weight_kg":0,"reps":0,"seconds":45}]}]}]}
```

weekday 为 1（周一）至 7（周日）的整数，不可重复。每天的 exercises 可为空，非空时动作和组的格式及上限同训练。计划中的组为预定组，不产生训练量或热量。空 items 从今天清空计划。同日多次保存替换当天版本，跨日保存保留旧版。训练修改、删除和计划保存使用用户锁串行化，多个完整更新以最后成功写入为准。

## MET 与热量估算

采用 2024 Adult Compendium 的固定活动假设。距离、组间休息及计时组秒数仅作记录。整场只使用一次 duration_min。实际强度、停顿和个体差异会影响消耗，结果仅供估算。

| intensity | MET | 活动假设 | 原表与代码 |
| --- | ---: | --- | --- |
| general | 3.5 | 多动作、不同阻力，每组约 8–15 次 | [力量训练 02054](https://pacompendium.com/conditioning-exercise/) |
| vigorous | 6.0 | 高强度负重训练 | [力量训练 02050](https://pacompendium.com/conditioning-exercise/) |
| circuit | 5.0 | 中等强度循环训练 | [循环训练 02035](https://pacompendium.com/conditioning-exercise/) |
| walk | 3.8 | 平坦硬地中速步行，2.8–3.4 mph | [步行 17190](https://pacompendium.com/walking/) |
| run | 8.5 | 跑步，5.0–5.2 mph | [跑步 12030](https://pacompendium.com/running/) |
| cycle | 6.8 | 休闲骑行，10–11.9 mph | [骑行 01020](https://pacompendium.com/bicycling/) |
| swim | 5.8 | 休闲慢速自由泳往返 | [水上活动 18240](https://pacompendium.com/water-activities/) |

总消耗 `gross_kcal = MET × weight_kg × duration_min / 60`。活动消耗 `active_kcal = (MET − 1) × weight_kg × duration_min / 60`。两项独立四舍五入至两位小数。日能量账使用活动消耗，避免把这段时间的静息消耗再加一次。

## 注册、迁移与个人副本

应用统一调用一次 `app.api.fitness.training.register(api)`。迁移 `f10000000001` 接在 `e2b0455df021` 后。模型位于 `app.models.training`，导出时两表均按当前 user_id 限定。

- `Workout` 对应 `workouts`。每行一场，`record_date` 对应接口 date。其余业务列同保存结果，`exercises` 为含组明细的 JSON 数组。
- `WorkoutPlan` 对应 `workout_plans`。按 `user_id, effective_date` 唯一。导出所有版本，含清空记录，`items` 为整周 JSON 数组。
- 两表都有 id、created_at、updated_at。日期和时间按 ISO 8601 序列化，数据库定点数转 JSON 数字，JSON 列直接输出数组。
