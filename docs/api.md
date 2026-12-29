# 三高健康管理小程序接口文档

## V2.1 算法接口

下列路径统一加 /api/v1。需要用户凭证及有效健康授权。凭证缺失返回 401，管理员身份不适用或授权不完整返回 403。成功结果位于 data。当天以北京时间为准。

|页面|请求|输入和返回|
|---|---|---|
|饮食|GET /nutrition/optimize|返回可选食材数组，每项含字符串 id、name。|
|饮食|POST /nutrition/optimize|输入见下。返回 foods、summary、meal_type。未经确认不保存。草稿保存继续调用 POST /daily-records/{id}/meals。参数错误返回 400，无可行解或显示精度复验失败返回 42201 / HTTP 422，求解未完成返回 50303 / HTTP 503。|
|趋势|GET /predictions/compare?field=fasting_glucose|支持 fasting_glucose（默认）、postprandial_glucose、systolic_pressure、diastolic_pressure。按今天计算明日估值。数据不足返回 200 和 status=insufficient、pairs、required、reason。忙碌或模型失败分别返回 50301、50302 和 HTTP 503。|
|成长分析|GET /fitness/progress?days=30&target_reps=8|沿用 date 与 days。target_reps 为 1 至 30 的整数，默认 10。training.records 每项新增 strength，含 epley、unit、peak、working_sets、reached、target、min_rir、hint。不适用时为 null。|
|问答|POST /ai/conversations/{id}/messages|沿用 retrieval_mode=relevant。use_daily_context=true 时可检索本人资料，语义匹配或重排时 retrieval 可含 semantic=true。发送必须带 cloud_consent=true。成功回复仅来自 DeepSeek。|
|报告|POST /reports/{id}/recognize|沿用图片、PDF 上传和进度接口。命中表格结构时 extraction_notes 增加复核行数及补充指标数。用户仍须核对并确认。|

配餐请求示例

~~~json
{"foods":["169757","170379","171077"],"calories":520,"protein_g":30,"salt":1,"meal_type":"lunch"}
~~~

foods 选 2 至 8 个不同 ID。热量目标大于 0 且不超过 3000 kcal，蛋白质下限为 0 至 300 g，盐上限为 0 至 30 g。餐次支持 breakfast、lunch（默认）、dinner、extra。范围仅用于输入校验。

比较成功时 status=ok。date 为预测日，tree、baseline 为树模型与原趋势估计，tree_mae、baseline_mae 为 validation_count 次回测平均绝对误差。preferred 为本次优先参考方法。base 是树模型起点，effects 数组含 name、delta、missing。glucose 只在血糖项返回 mae 和 rmse。血糖单位 mmol/L，血压单位 mmHg。仅当今天已记录、最近 23 天有至少 13 天实测、近 90 天以前 7 个有效日为初始历史且有至少 24 对相邻日样本时运行。原 /predictions/vitals 不变。

## V2.0 页面接口增量

以 [已注册路由](接口路由清单.md) 和 [可运行请求样例](../backend/integration_tests/test_all_api_contracts.py) 为准。以下省略 /api/v1 前缀，个人资源需要 Bearer 凭证。健康资源受授权状态约束。日期使用北京时间 YYYY-MM-DD。JSON 成功返回 code、message、data，图片与报告原件按二进制返回。错误时先检查 HTTP 状态和业务码。

|页面|请求|输入与结果|
|---|---|---|
|每日记录|GET /daily-records/summary|必传 date，返回 events、alerts、notify、due、intake、active、baseline 和 balance。查询不补建日记|
|体检报告|POST /reports/upload|multipart 的 file、report_date、source。duplicate=reject 时同一用户已上传相同内容返回 409|
|体检报告|POST /reports/{id}/recognize?background=1|后台执行，重复执行可返回 409，队列满返回 429。省略 background 保留同步方式|
|体检报告|GET /reports/{id}/progress、GET /reports/{id}/original|轮询进度及鉴权查看原件。GET /reports/history 支持 q 和 date|
|体检报告|PUT /reports/{id}/indicators、PATCH /reports/{id}|提交完整 items 复核并重算状态，再提交 {"action":"confirm"} 确认。确认后进入统计|
|运动减脂|POST /fitness/workouts、PUT /fitness/workouts/{id}|可选 grade_pct 和 heart_rate。坡度配合 distance_km、duration_min 及 walk 或 run|
|成长分析|GET /fitness/progress、GET /monitoring/review|date 默认今天，days 取 7、30 或 90。依次返回 training、body 和统计 stats、pairs、reports 等|
|成长分析|PUT /fitness/progress?date=日期|整日替换 chest、hip、arm、thigh、activity、weekly、protein，围度单位 cm。weekly 为整数。传空对象会清除已有当日指标，保留照片|
|成长分析|POST、GET、DELETE /fitness/photo?date=日期|file 图片上传、查看或删除所选日自己的照片。每日一张，重复上传会替换|
|饮食|POST /nutrition/parse|{"text":"早餐两个鸡蛋、150克米饭"} 返回 meal_type、foods 和 summary。需再保存餐食|
|饮食|POST /nutrition/label|multipart 图片 file，可选 serving 为与原标签同单位的食用量，默认 100。返回 per_100、food、confidence|
|饮食|GET、POST、DELETE /nutrition/templates|GET 可传 date，返回 templates 和 recent。POST 传 name 及 meal_id 或 foods。DELETE 带查询参数 id|
|AI|POST /ai/conversations/{id}/messages|content、retrieval_mode、use_daily_context、related_date、cloud_consent、context_ids。必须同意发给 DeepSeek，legacy 也按 relevant 处理。返回 provider_status，可能附有 draft|
|数据管理|DELETE /me/account|仅本人，JSON 必须为 {"confirmation":"永久注销"}。共享模拟环境默认拒绝。成功返回 closed 与 pending_files|

### AI 调用示例

~~~json
{"content":"我想知道150克米饭的热量","retrieval_mode":"relevant","use_daily_context":false,"cloud_consent":true}
~~~

GET /ai/conversations 的 data.deepseek_configured 仅表示当前后端已加载密钥，未验证网络与余额。消息返回的 data.total_tokens 只取自 DeepSeek 本次响应的 usage.total_tokens，服务方未返回时省略。用量仅供后台联调，聊天正文、历史摘要和界面不显示。未配置、跳过调用、域名解析失败或请求超时等状态会通过 provider_status 说明。

缺少授权或明确拒绝时返回 HTTP 400，既不调用模型也不写入消息。每条通过鉴权和请求校验且 cloud_consent=true 的问题都会尝试调用 DeepSeek。无匹配、文本里日期无效、本地检索失败、餐食草稿和安全提示都不拦截请求。provider_status=ok 且 retrieval.mode=deepseek 才计为真实云端成功。未配置、限流、连接失败或回复校验失败均不使用本地回答。接口不会自动执行生成的指令。发生 40303 后应清除受保护视图并重新核验授权。

## V1.3 实际运行约定

- 图片和 PDF 使用本地识别。PDF 至多 30 页，每次最多处理 8 页需要 OCR 的页面。识别、进度、详情均返回字符串数组 `extraction_notes`。详情中的 confidence 为 OCR 文字框识别分的均值，混合报告只计 OCR 页并按页平均，纯文字 PDF 或人工修改后为 null。分数不能用于判断指标是否正确。确认有异常标记的报告会在报告日期生成提醒，删除报告同步清理提醒。
- 预测采用 AdaptiveVitalForecast 1.3。每项指标独立返回 metrics 中的 status、sample_count、last_date、method、validation_mae。候选方法包括 ewma、last、damped_trend、weekday。误差单位与对应指标相同。按近 30 天实测天数判断，至少需 max(7, days) 天，最后一次实测距今不超过 3 天。数据不足或过期返回空值。监测页面 flags 同时显示测量场景提示、报告原标记及个人历史偏离。
- 每日 nutrition.insights 与餐食 summary.insights 同为字符串数组。仅在营养素数据齐全时统计该营养素的最大贡献来源及份额，缺项会提示补录。
- 客户端发消息时设置 retrieval_mode 为 relevant，成功时 retrieval.mode 固定为 deepseek。详见 6.6。

## V1.2 接口基础

新增 POST /api/v1/nutrition/resolve。餐食新增和修改共用按项估算与手动覆盖，明细含来源快照，七项日汇总附缺失列表。详见[饮食补全接口、示例和复现](饮食智能补全.md)。

[85 个方法与路径](接口路由清单.md) 由 Flask 自动导出，每行链接到具体实现。[可执行示例](../backend/integration_tests/test_all_api_contracts.py) 依次演示登录、每日记录、报告、问答、个人资料、授权和管理员操作。下文旧版设计中的固定数值、预期模型、未注册路径和字段示例仅供追溯，联调以上述清单和下列规则为准。

V1.1 新增 [16 个运动与监测方法](运动与监测接口.md)，包括 [训练入参、计划及计量](training.md) 和 [三高监测与来源合并](monitoring.md)。本次升级默认启用 1.1 版健康授权。日历覆盖独立测量、体测和实际训练，只有日历标记的日期可能还没有每日表单。

|功能|V1.1 请求及返回约定|
|---|---|
|身份|除健康检查、两类登录与公开随机头像路径外，默认需 Authorization 请求头，格式为 Bearer 加空格和令牌。管理员独立会话最长八小时。POST /auth/logout 撤销当前管理会话或当前用户全部旧版本令牌|
|授权|GET /me/consents 读取版本，PUT 提交 privacy_policy_accepted、user_agreement_accepted、health_data_consent 三项布尔值。撤回后访问健康域返回 40303，普通资料隐藏年龄和健康字段|
|档案|GET /me/profile 返回脱敏电话。PUT /me/profile 仅传改动字段，不回写星号。头像走 POST /me/avatar，单文件 file，限制 2 MiB。健康档案 PUT /me/health-profile，身高体重缺失不返回旧 BMI|
|每日|GET /daily-records/today 按北京时间按需创建，GET /daily-records?date=YYYY-MM-DD 读取历史，缺失返回 40401。POST /daily-records 明确补录，拒绝未来日。GET /daily-records/calendar?month=YYYY-MM 读记录和预警|
|待办|PUT /daily-task-templates/current 提交 effective_date 和 items。仅允许当天保存，至少一条，按名称匹配当日已有项。PATCH /daily-tasks/{id} 提交布尔 is_done，历史日拒绝写入|
|趋势|GET /trends/vitals?range=7d 支持 7d、30d、90d，支持 start_date 和 end_date，空日返回空值。小程序和网页使用 GET /predictions/vitals?days=1 显示明日预测。接口仍支持 1 至 30 天。status、metrics、predictions 与 explanation 描述各项可用性，缺样本时预测数组可为空|
|报告|POST /reports/upload 使用 multipart/form-data，文件字段 file，来源 source，日期 report_date。上传请求总长最多 10 MiB，非加密 PDF 至多 30 页。POST /reports/{id}/recognize 同步识别，GET /reports/{id}/progress 只读，检查返回的 status，失败也可能是 HTTP 200|
|报告校对|GET 或 PUT /reports/{id}/indicators。PUT 以 items 整组替换 1 至 100 项。indicator_name、value 必填，status 支持 normal、high、low、abnormal、unknown，缺省为 unknown。待核对项目不可确认。PATCH /reports/{id} 传 action=confirm，完成后禁止重复覆盖，状态冲突返回 409|
|问答|POST /ai/conversations/{id}/messages 传 content 和 cloud_consent=true，可选 use_daily_context 与 related_date。所有新回答均由 DeepSeek 生成。报告只选本人已确认数据|
|管理|仅管理员凭证可访问 /admin 下的用户、复核、公告与食物库。请求中需明确审核状态，批量操作按登录身份校验|
|用户副本|GET /me/data-export 提供登录用户个人数据 JSON 副本，独立授权管理页面使用，不含文件路径和访问令牌。没有 PDF 或 Excel 数据导出菜单|

报告状态依次为 uploaded、recognizing、extracting、review_pending 和 completed，识别失败为 failed，审核退回为 rejected。失败可重试或手工录入，退回可校正。请求前缀统一为 /api/v1，JSON 包装为 code、message、data。其余示例详见 [验收说明](验收说明.md)。

## 早期按页面划分的接口设计

当前小程序底部四个主页面为每日记录、运动、`AI`、`我的`。体检报告上传和 OCR 识别属于每日记录页面里的功能入口。

## 1. 基础约定

### 1.1 接口地址

开发环境：

```text
http://127.0.0.1:15000/api/v1
```

开发服务地址在 `frontend/miniprogram/config/index.js` 配置，接口封装在 `frontend/miniprogram/services/api.js`。

### 1.2 请求格式

普通接口使用 JSON：

```http
Content-Type: application/json
Authorization: Bearer <token>
```

上传图片或 PDF 使用表单文件：

```http
Content-Type: multipart/form-data
Authorization: Bearer <token>
```

### 1.3 通用返回格式

成功：

```json
{
  "code": 0,
  "message": "success",
  "data": {}
}
```

失败：

```json
{
  "code": 40001,
  "message": "参数错误",
  "data": null
}
```

### 1.4 常用状态码

| code | 含义 | 说明 |
| --- | --- | --- |
| 0 | 成功 | 请求处理成功 |
| 40001 | 参数错误 | 缺少参数、格式不正确 |
| 40101 | 未登录 | token 缺失或过期 |
| 40301 | 无权限 | 用户无权访问该资源 |
| 40401 | 数据不存在 | 查询对象不存在 |
| 40901 | 数据冲突 | 重复提交、版本冲突 |
| 50001 | 服务异常 | 后端内部错误 |
| 40002 | 未授权 AI 对话 | 未明确同意将问题与检索结果发送至 DeepSeek |
| 50201 | DeepSeek 回复不可用 | 网络、上游响应或内容校验失败 |
| 50301 | DeepSeek 暂不可用 | 未配置或上游限流 |
| 50003 | OCR 服务异常 | OCR 识别失败 |

### 1.5 时间格式

| 类型 | 格式 | 示例 |
| --- | --- | --- |
| 日期 | `YYYY-MM-DD` | `2026-08-18` |
| 月份 | `YYYY-MM` | `2026-08` |
| 时间 | `HH:mm` | `20:30` |
| 日期时间 | ISO 8601 | `2026-08-18T08:30:00+08:00` |

### 1.6 身份环境说明

本地开发默认使用 `WECHAT_LOGIN_MODE=mock`，便于在没有 AppSecret 时联调；生产环境强制使用
`WECHAT_LOGIN_MODE=code2session`，后端以微信返回的 `openid`/`unionid` 创建或匹配独立用户。
生产配置若缺少 AppID、AppSecret，或仍使用 mock 登录，应用会拒绝启动。

## 2. 页面接口总览

| 页面 | 功能 | 主要接口 |
| --- | --- | --- |
| 每日记录 | 默认打开今日记录 | `GET /daily-records/today` |
| 每日记录 | 查看某一天记录 | `GET /daily-records?date=2026-08-18` |
| 每日记录 | 大日历记录标记 | `GET /daily-records/calendar?month=2026-08` |
| 每日记录 | 编辑今日待办表单 | `GET /daily-records/{record_id}/tasks`、`PATCH /daily-tasks/{task_id}`、`PUT /daily-task-templates/current` |
| 每日记录 | 录入血压血糖 | `PATCH /daily-records/{record_id}/vitals` |
| 每日记录 | 录入饮食 | `GET /daily-records/{record_id}/meals`、`POST /daily-records/{record_id}/meals` |
| 每日记录 | 趋势和预测 | `GET /trends/vitals`、`GET /predictions/vitals` |
| 每日记录 | 报告上传和 OCR | `POST /reports/upload`、`POST /reports/{report_id}/recognize`、`GET /reports/{report_id}/progress` |
| AI | AI 对话 | `POST /ai/conversations`、`POST /ai/conversations/{conversation_id}/messages` |
| AI | 对话记录 | `GET /ai/conversations`、`GET /ai/conversations/{conversation_id}/messages` |
| 我的 | 用户头像、年龄、电话、用户名 | `GET /me/profile`、`PUT /me/profile` |
| 我的 | 健康档案摘要编辑 | `PUT /me/health-profile` |
| 我的 | 提醒设置 | `GET /me/settings`、`PUT /me/settings` |
| 首次使用/我的 | 隐私政策、用户协议和健康数据授权留痕 | `GET /me/consents`、`PUT /me/consents` |
| 管理员 | 用户、报告、食物、公告维护 | `/admin/*` |

## 3. 登录与用户身份

### 3.1 微信登录

```http
POST /auth/wechat-login
```

用途：小程序调用 `wx.login` 获得 `code` 后，发送给后端换取登录 token。

请求体：

```json
{
  "code": "wx_login_code",
  "nickname": "李明",
  "avatar_url": "https://example.com/avatar.png"
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "token": "jwt_token",
    "user": {
      "id": 1,
      "nickname": "李明",
      "age": 56,
      "phone": "138****0926",
      "avatar_url": ""
    }
  }
}
```

后端在 `code2session` 模式下调用微信官方接口，只保存 `openid` 和可选 `unionid`，不持久化
`session_key`。每次成功或失败登录都会写入脱敏审计记录。Token 内含用户令牌版本；账号被管理员
停用或用户退出登录后，旧 Token 立即失效。登录 `code` 只能使用一次，客户端遇到 401 后必须重新
调用 `wx.login` 获取新 code。

### 3.2 退出登录

```http
POST /auth/logout
```

需要携带用户 Bearer Token。退出后服务端递增 `token_version`，当前用户此前签发的所有 Token 都会失效。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": true
}
```

## 4. 每日记录页面接口

每日记录是用户打开小程序后的默认首页。页面需要展示日期、大日历入口、今日待办、血压血糖、饮食、趋势、体检报告上传和异常提醒。

### 4.1 获取今日记录

```http
GET /daily-records/today
```

用途：用户打开小程序时默认加载今日表单。如果今天还没有记录，后端自动创建一条当天 `daily_records`，并根据当前有效待办模板生成当天待办快照。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "record": {
      "id": 101,
      "record_date": "2026-08-18",
      "completion_rate": 80,
      "status": "editing"
    },
    "tasks": [
      {
        "id": 1001,
        "task_name": "晨间血压",
        "is_done": true,
        "completed_at": "2026-08-18T08:10:00+08:00",
        "sort_order": 1
      },
      {
        "id": 1002,
        "task_name": "空腹血糖",
        "is_done": true,
        "completed_at": "2026-08-18T08:20:00+08:00",
        "sort_order": 2
      },
      {
        "id": 1003,
        "task_name": "晚间复测",
        "is_done": false,
        "completed_at": null,
        "sort_order": 3
      }
    ],
    "vitals": {
      "systolic_pressure": 138,
      "diastolic_pressure": 86,
      "fasting_glucose": 6.8,
      "postprandial_glucose": 8.4
    },
    "nutrition": {
      "calories": 1680,
      "sugar": 28,
      "fat": 42,
      "salt": 4.8
    },
    "alerts": [
      {
        "id": 501,
        "level": "medium",
        "title": "空腹血糖偏高",
        "description": "建议晚餐减少精制碳水，饭后散步 20-30 分钟。"
      }
    ]
  }
}
```

### 4.2 查询指定日期记录

```http
GET /daily-records?date=2026-08-17
```

用途：用户在日历中点击某一天时，查看该日期的历史记录。

查询参数：

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| date | string | 是 | 要查看的日期 |

返回：结构同 `GET /daily-records/today`。

说明：如果查询的是历史日期，不应自动套用最新待办模板。历史日期只返回当时已经生成的 `daily_tasks` 快照。

### 4.3 获取日历月份标记

```http
GET /daily-records/calendar?month=2026-08
```

用途：大日历展示某个月哪些日期有记录、哪些日期有异常、哪些日期记录完成。

查询参数：

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| month | string | 是 | 月份，格式 `YYYY-MM` |

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "month": "2026-08",
    "days": [
      {
        "date": "2026-08-17",
        "has_record": true,
        "completion_rate": 100,
        "has_alert": false
      },
      {
        "date": "2026-08-18",
        "has_record": true,
        "completion_rate": 80,
        "has_alert": true
      }
    ]
  }
}
```

### 4.4 更新每日记录基础字段

```http
PATCH /daily-records/{record_id}
```

用途：保存当天备注、情绪、睡眠等基础记录字段。如果前端暂时没有这些字段，可以后端先预留。

请求体：

```json
{
  "note": "今天晚饭吃得较清淡",
  "mood": "平稳"
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": 101,
    "record_date": "2026-08-18",
    "note": "今天晚饭吃得较清淡",
    "mood": "平稳"
  }
}
```

### 4.5 更新血压血糖

```http
PATCH /daily-records/{record_id}/vitals
```

用途：用户在每日记录中录入或修改血压、血糖。

请求体：

```json
{
  "systolic_pressure": 138,
  "diastolic_pressure": 86,
  "fasting_glucose": 6.8,
  "postprandial_glucose": 8.4,
  "measured_at": "2026-08-18T08:20:00+08:00"
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": 301,
    "daily_record_id": 101,
    "systolic_pressure": 138,
    "diastolic_pressure": 86,
    "fasting_glucose": 6.8,
    "postprandial_glucose": 8.4,
    "risk_level": "medium",
    "advice": "空腹血糖偏高，建议减少晚间精制碳水。"
  }
}
```

### 4.6 获取当天待办

```http
GET /daily-records/{record_id}/tasks
```

用途：显示当天表单里的待办列表。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": [
    {
      "id": 1001,
      "task_name": "晨间血压",
      "is_done": true,
      "completed_at": "2026-08-18T08:10:00+08:00",
      "sort_order": 1
    },
    {
      "id": 1002,
      "task_name": "空腹血糖",
      "is_done": false,
      "completed_at": null,
      "sort_order": 2
    }
  ]
}
```

### 4.7 勾选或取消当天待办

```http
PATCH /daily-tasks/{task_id}
```

用途：用户点击某条待办的完成状态。这个接口只修改某一天的快照，不修改长期模板。

请求体：

```json
{
  "is_done": true
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": 1002,
    "task_name": "空腹血糖",
    "is_done": true,
    "completed_at": "2026-08-18T08:30:00+08:00"
  }
}
```

### 4.8 获取当前待办模板

```http
GET /daily-task-templates/current?date=2026-08-18
```

用途：进入“编辑今日待办”时，获取当前日期生效的待办模板。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "template_id": 21,
    "version_no": 2,
    "effective_from": "2026-08-18",
    "effective_to": null,
    "items": [
      {
        "id": 201,
        "task_name": "晨间血压",
        "sort_order": 1
      },
      {
        "id": 202,
        "task_name": "空腹血糖",
        "sort_order": 2
      },
      {
        "id": 203,
        "task_name": "晚间复测",
        "sort_order": 3
      }
    ]
  }
}
```

### 4.9 更新待办模板

```http
PUT /daily-task-templates/current
```

用途：用户编辑今日待办内容，例如新增、删除、改名、调整排序。

请求体：

```json
{
  "effective_date": "2026-08-18",
  "items": [
    {
      "task_name": "晨间血压",
      "sort_order": 1
    },
    {
      "task_name": "空腹血糖",
      "sort_order": 2
    },
    {
      "task_name": "晚间复测",
      "sort_order": 3
    }
  ]
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "template_id": 22,
    "version_no": 3,
    "effective_from": "2026-08-18",
    "effective_to": null,
    "items": [
      {
        "id": 301,
        "task_name": "晨间血压",
        "sort_order": 1
      },
      {
        "id": 302,
        "task_name": "空腹血糖",
        "sort_order": 2
      },
      {
        "id": 303,
        "task_name": "晚间复测",
        "sort_order": 3
      }
    ]
  }
}
```

业务规则：

1. 待办属于某一天的每日表单，保存到 `daily_tasks` 快照表。
2. 每天 24:00，也就是次日 00:00，系统根据当前生效模板生成新一天的待办快照。
3. 用户修改待办内容时，从 `effective_date` 开始创建新的模板版本。
4. `effective_date` 之前的待办快照保持不变。
5. `effective_date` 当天如果已经生成待办，后端只重建当天快照，同名待办尽量保留完成状态。
6. `effective_date` 之后的日期继续沿用新模板，直到下一次用户修改。

### 4.10 手动生成某日待办快照

```http
POST /daily-records/{record_id}/tasks/generate
```

用途：定时任务失败或开发调试时，手动为某一天生成待办快照。正式环境中主要由定时任务调用。

请求体：

```json
{
  "date": "2026-08-19"
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "record_id": 102,
    "generated_count": 3
  }
}
```

### 4.11 获取饮食记录

```http
GET /daily-records/{record_id}/meals
```

用途：查看当天三餐和营养统计。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "meals": [
      {
        "id": 401,
        "meal_type": "breakfast",
        "meal_name": "早餐",
        "foods": [
          {
            "name": "燕麦粥",
            "amount": "1 碗",
            "calories": 180,
            "sugar": 3.2,
            "fat": 2.1,
            "salt": 0.3
          }
        ]
      }
    ],
    "summary": {
      "calories": 1680,
      "sugar": 28,
      "fat": 42,
      "salt": 4.8
    }
  }
}
```

### 4.12 新增饮食记录

```http
POST /daily-records/{record_id}/meals
```

请求体：

```json
{
  "meal_type": "dinner",
  "meal_name": "晚餐",
  "foods": [
    {
      "name": "糙米饭",
      "amount": "半碗",
      "calories": 120,
      "sugar": 1.1,
      "fat": 0.8,
      "salt": 0.1
    },
    {
      "name": "清炒西兰花",
      "amount": "1 份",
      "calories": 90,
      "sugar": 2.6,
      "fat": 4.5,
      "salt": 0.7
    }
  ]
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": 402,
    "meal_type": "dinner",
    "meal_name": "晚餐"
  }
}
```

### 4.13 修改饮食记录

```http
PUT /meals/{meal_id}
```

请求体同新增饮食记录。

### 4.14 删除饮食记录

```http
DELETE /meals/{meal_id}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": true
}
```

### 4.15 获取血压血糖趋势

```http
GET /trends/vitals?range=7d
```

查询参数：

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| range | string | 否 | `7d`、`30d`、`90d` |
| start_date | string | 否 | 开始日期 |
| end_date | string | 否 | 结束日期 |

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "range": "7d",
    "points": [
      {
        "date": "2026-08-12",
        "systolic_pressure": 132,
        "diastolic_pressure": 84,
        "fasting_glucose": 6.2
      },
      {
        "date": "2026-08-18",
        "systolic_pressure": 138,
        "diastolic_pressure": 86,
        "fasting_glucose": 6.8
      }
    ]
  }
}
```

### 4.16 获取血压血糖预测

```http
GET /predictions/vitals?days=1
```

趋势页指定 days=1，返回以服务端北京时间为准的明日血压和血糖估算。历史实测范围不影响预测天数。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "model_name": "AdaptiveVitalForecast",
    "model_version": "1.3",
    "days": 1,
    "predictions": [
      {
        "date": "2026-08-19",
        "systolic_pressure": 136,
        "diastolic_pressure": 85,
        "fasting_glucose": 6.6,
        "risk_level": null
      }
    ],
    "explanation": "按各指标历史滚动验证结果选择预测方法。预测不能替代实测。"
  }
}
```

### 4.17 获取异常提醒

```http
GET /alerts?date=2026-08-18
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": [
    {
      "id": 501,
      "alert_type": "glucose",
      "level": "medium",
      "title": "空腹血糖偏高",
      "description": "空腹血糖 6.8 mmol/L，建议关注晚餐结构。",
      "is_read": false,
      "created_at": "2026-08-18T08:40:00+08:00"
    }
  ]
}
```

### 4.18 标记提醒已读

```http
PATCH /alerts/{alert_id}/read
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": true
}
```

## 5. 体检报告上传与 OCR 接口

这些接口服务于每日记录页面中的“上传体检报告”模块。用户点击虚线框后选择拍照或相册图片，也可以上传 PDF。

### 5.1 上传体检报告文件

```http
POST /reports/upload
```

请求格式：`multipart/form-data`

表单字段：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| file | file | 是 | 图片或 PDF |
| source | string | 否 | `camera`、`album`、`pdf` |
| report_date | string | 否 | 体检日期 |

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "report_id": 601,
    "file_name": "体检报告.pdf",
    "file_type": "pdf",
    "status": "uploaded",
    "progress": 0
  }
}
```

### 5.2 开始 OCR 识别

```http
POST /reports/{report_id}/recognize
```

点击“开始识别”后同步执行，前端可并发轮询进度。成功时仍需校对。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "report_id": 601,
    "status": "review_pending",
    "progress": 100,
    "message": "已提取 3 项，请对照原报告核对数值、单位和异常标记",
    "extraction_notes": ["第 1 页 · 扫描 OCR（原方向）"]
  }
}
```

### 5.3 查询识别进度

```http
GET /reports/{report_id}/progress
```

用途：前端每隔 1-2 秒轮询一次，用于更新识别进度条。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "report_id": 601,
    "status": "extracting",
    "progress": 70,
    "message": "正在提取关键指标"
  }
}
```

状态枚举：

| status | 含义 |
| --- | --- |
| uploaded | 已上传 |
| recognizing | OCR 识别中 |
| extracting | 指标提取中 |
| review_pending | 等待人工复核 |
| completed | 识别完成 |
| failed | 识别失败 |

### 5.4 获取报告详情

```http
GET /reports/{report_id}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": 601,
    "file_name": "体检报告.pdf",
    "file_type": "pdf",
    "report_date": "2026-08-18",
    "status": "review_pending",
    "confidence": 0.92,
    "summary": "空腹血糖、总胆固醇偏高",
    "created_at": "2026-08-18T10:00:00+08:00"
  }
}
```

### 5.5 获取报告指标

```http
GET /reports/{report_id}/indicators
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": [
    {
      "id": 701,
      "indicator_name": "空腹血糖",
      "indicator_code": "GLU",
      "value": 6.8,
      "unit": "mmol/L",
      "reference_range": "3.9-6.1",
      "status": "high",
      "risk_level": "medium"
    },
    {
      "id": 702,
      "indicator_name": "总胆固醇",
      "indicator_code": "TC",
      "value": 5.9,
      "unit": "mmol/L",
      "reference_range": "<5.2",
      "status": "high",
      "risk_level": "medium"
    }
  ]
}
```

### 5.6 获取报告历史

```http
GET /reports/history?page=1&page_size=10
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "items": [
      {
        "id": 601,
        "file_name": "2026 春季体检报告",
        "report_date": "2026-08-18",
        "status": "review_pending",
        "summary": "空腹血糖、总胆固醇偏高"
      }
    ],
    "page": 1,
    "page_size": 10,
    "total": 1
  }
}
```

## 6. AI 页面接口

AI 页面提供健康问答、对话记录、快捷提问和风险摘要。后端调用 DeepSeek。个人记录仅在用户开启「结合个人记录」后按当前账号查询，Chroma 存放公开示例。

### 6.1 获取快捷问题

```http
GET /ai/quick-questions
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": [
    "晚饭怎么吃",
    "血压偏高怎么办",
    "报告异常怎么看",
    "今天适合运动吗"
  ]
}
```

### 6.2 获取 AI 页面上下文摘要

```http
GET /ai/context/today?date=2026-08-18
```

用途：AI 页面展示“来自每日记录”的风险摘要。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "date": "2026-08-18",
    "risk_cards": [
      {
        "label": "空腹血糖",
        "value": "6.8",
        "unit": "mmol/L",
        "level": "medium"
      },
      {
        "label": "收缩压",
        "value": "138",
        "unit": "mmHg",
        "level": "medium"
      }
    ],
    "summary": "今日空腹血糖和收缩压略高，建议控制晚餐碳水和盐分。"
  }
}
```

### 6.3 创建 AI 会话

```http
POST /ai/conversations
```

请求体：

```json
{
  "title": "晚饭怎么吃",
  "source": "daily_record",
  "related_date": "2026-08-18"
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "conversation_id": 801,
    "title": "晚饭怎么吃",
    "created_at": "2026-08-18T18:00:00+08:00"
  }
}
```

### 6.4 获取 AI 会话列表

```http
GET /ai/conversations?page=1&page_size=20
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "items": [
      {
        "id": 801,
        "title": "晚饭怎么吃",
        "last_message": "晚餐主食建议控制在半碗左右...",
        "related_date": "2026-08-18",
        "updated_at": "2026-08-18T18:02:00+08:00"
      }
    ],
    "page": 1,
    "page_size": 20,
    "total": 1
  }
}
```

### 6.5 获取某个会话消息

```http
GET /ai/conversations/{conversation_id}/messages
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": [
    {
      "id": 9001,
      "role": "user",
      "content": "最近空腹血糖偏高，晚饭应该怎么吃？",
      "created_at": "2026-08-18T18:01:00+08:00"
    },
    {
      "id": 9002,
      "role": "assistant",
      "content": "晚餐主食建议控制在半碗左右，优先选择杂粮、豆制品和深色蔬菜，饭后散步 20-30 分钟。",
      "created_at": "2026-08-18T18:02:00+08:00"
    }
  ]
}
```

### 6.6 发送消息并获取 AI 回复

```http
POST /ai/conversations/{conversation_id}/messages
```

新版客户端请求示例

~~~json
{
  "content": "150克米饭热量",
  "retrieval_mode": "relevant",
  "cloud_consent": true,
  "context_ids": [],
  "use_daily_context": false
}
~~~

结果包含 user_message、assistant_message 和 retrieval。检索对象包含 collection、mode、hit_count、items。每条命中有 position、source、source_id 和 content。

| 选择 | 行为 |
|---|---|
| relevant | 本地工具计算或按中文词组、别名、BM25 与余弦相似度检索最多 3 条。必须由 DeepSeek 回答，空命中也能对话 |
| legacy 或省略 | 同样按 relevant 处理，不发送随机记录 |
| 其他值 | HTTP 400 |

use_daily_context 为布尔值，默认 false。关闭时不检索个人记录。个人记录按登录用户隔离，体检报告仅取已确认数据。related_date 采用 YYYY-MM-DD，提问中明确日期优先，支持今天、昨天、最近和历史。cloud_consent 必须显式为 true。客户端只在用户开启「结合个人记录」后才传 use_daily_context=true。

context_ids 是可选数组，最多含三个正整数，非空仅允许在已授权的 relevant 请求中使用。客户端传本会话连续成功的云端回复 ID。服务端仅取同用户、同会话、相同个人记录开关下的连续云端问答，每轮问题和回答上限分别为 400 字和 500 字，不附带旧的原始依据。首次提问、新建或重新打开会话、切换个人记录开关后清空上下文。历史供理解追问，查询具体数值时重新检索。

后端会把问题原文、本地搜索结果、个人记录授权状态、检索状态以及可选的最近对话放入同一条模型请求。本地搜索结果最多 3 条，合计最多 2400 个正文字符，仅附来源和内容，不附数据库 ID。无结果时发送空数组，查询异常时另标记“检索失败”。餐食草稿仍需用户核对，模型不能代为保存。关闭个人记录后，用户输入的问题仍会发给 DeepSeek。

无结果时发给模型的用户消息示例

~~~json
{"问题":"你好，聊聊周末吧","本地搜索结果":[],"检索状态":"无结果","允许使用个人记录":false}
~~~

当 retrieval.mode 为 deepseek，assistant_message.content 是模型回复正文，assistant_message.mode 为 deepseek，assistant_message.evidence 单独提供可折叠的参考内容，无依据时为空字符串。历史消息同样返回这些字段。界面不显示用量。密钥未配置或上游限流返回 HTTP 503（50301），其他上游错误、模型超时或回复未通过检查返回 HTTP 502（50201）。此时 data 只包含 provider_status，message 提供失败原因，本轮问题和回答都不写入消息表。客户端保留输入便于重试。已有历史消息不作改写。

### 6.7 删除 AI 会话

```http
DELETE /ai/conversations/{conversation_id}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": true
}
```

## 7. 我的页面接口

我的页面包含用户资料、健康档案、提醒设置以及隐私与账号安全入口；首次使用时先完成协议和敏感健康数据授权。

### 7.1 获取个人资料和健康档案

```http
GET /me/profile
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "user": {
      "id": 1,
      "avatar_url": "",
      "nickname": "李明",
      "age": 56,
      "phone": "138****0926"
    },
    "health_profile": {
      "gender": "男",
      "height_cm": 172,
      "weight_kg": 74,
      "bmi": 25.1,
      "medical_history": "轻度脂肪肝",
      "chronic_types": [
        "hypertension",
        "diabetes"
      ],
      "medications": "二甲双胍、氨氯地平"
    }
  }
}
```

### 7.2 更新个人资料

```http
PUT /me/profile
```

请求体：

```json
{
  "nickname": "李明",
  "age": 56,
  "phone": "13812340926",
  "avatar_url": ""
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "id": 1,
    "nickname": "李明",
    "age": 56,
    "phone": "138****0926",
    "avatar_url": ""
  }
}
```

### 7.3 更新健康档案摘要

```http
PUT /me/health-profile
```

请求体：

```json
{
  "gender": "男",
  "height_cm": 172,
  "weight_kg": 74,
  "medical_history": "轻度脂肪肝",
  "chronic_types": [
    "hypertension",
    "diabetes"
  ],
  "medications": "二甲双胍、氨氯地平"
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "gender": "男",
    "height_cm": 172,
    "weight_kg": 74,
    "bmi": 25.1,
    "medical_history": "轻度脂肪肝",
    "chronic_types": [
      "hypertension",
      "diabetes"
    ],
    "medications": "二甲双胍、氨氯地平",
    "updated_at": "2026-08-18T19:00:00+08:00"
  }
}
```

说明：BMI 由后端根据身高体重自动计算。

### 7.4 获取提醒设置

```http
GET /me/settings
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "alert_push_enabled": true,
    "daily_record_reminder_enabled": true,
    "daily_record_reminder_time": "20:30"
  }
}
```

### 7.5 更新提醒设置

```http
PUT /me/settings
```

请求体：

```json
{
  "alert_push_enabled": true,
  "daily_record_reminder_enabled": true,
  "daily_record_reminder_time": "20:30"
}
```

### 7.6 获取当前授权状态

```http
GET /me/consents
```

返回当前服务端要求的隐私政策、用户协议和健康数据授权版本，以及用户是否已经对三个当前版本完成确认。任一版本升级后，`required_complete` 自动变为 `false`，小程序会重新进入授权页。

### 7.7 保存授权记录

```http
PUT /me/consents
```

请求体：

```json
{
  "privacy_policy_accepted": true,
  "user_agreement_accepted": true,
  "health_data_consent": true
}
```

三个字段必须严格为 `true`。后端记录当前三个文档版本和确认时间，不接受客户端自报版本号，避免伪造或版本错配。

### 7.8 撤回健康数据授权

```http
POST /me/consents/withdraw
```

请求体必须包含明确确认语句：

```json
{ "confirmation": "撤回授权" }
```

撤回成功后记录 `withdrawn_at`，并立即将健康数据授权置为 `false`。启用 `HEALTH_CONSENT_REQUIRED=true` 时，用户访问每日记录、待办、饮食、趋势、预测、提醒、体检报告、AI健康上下文及健康档案写入接口会返回 HTTP 403、业务码 `40303`。个人资料、提醒设置、协议状态、个人数据导出、退出登录及重新授权仍可访问。再次调用 `PUT /me/consents` 会清除撤回时间并恢复健康功能。

### 7.9 导出当前用户数据副本

```http
GET /me/data-export
```

返回当前 Bearer Token 所属用户的账号资料、健康档案、设置、授权记录、每日记录、指标、饮食、待办、提醒、报告元数据与指标、AI会话和消息。响应包含 `schema_version`、UTC生成时间、各分类数量和数据正文。

安全排除项：openid、unionid、Token版本、登录审计IP哈希、报告实际存储URL、OCR内部文档ID和AI内部追踪ID。接口不会接受客户端提供 `user_id`，避免导出其他用户数据。

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "alert_push_enabled": true,
    "daily_record_reminder_enabled": true,
    "daily_record_reminder_time": "20:30"
  }
}
```

## 8. 管理员端接口

管理员端不是当前小程序底部 Tab，但原需求中包含用户管理、健康数据维护、饮食数据维护、报告审核和系统公告管理，因此后端保留接口。

### 8.1 用户列表

```http
GET /admin/users?page=1&page_size=20&keyword=李明
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "items": [
      {
        "id": 1,
        "nickname": "李明",
        "age": 56,
        "phone": "138****0926",
        "chronic_types": [
          "hypertension",
          "diabetes"
        ],
        "created_at": "2026-08-01T09:00:00+08:00"
      }
    ],
    "page": 1,
    "page_size": 20,
    "total": 1
  }
}
```

#### 8.1.1 用户健康档案详情

```http
GET /admin/users/{user_id}
```

仅管理员 Token 可访问。返回用户昵称、完整手机号、账号状态、登录次数、最近登录时间、性别、年龄、身高、体重、BMI、慢病类型、既往病史和用药情况；用户列表中的手机号仍保持脱敏。

#### 8.1.2 修改用户健康档案

```http
PUT /admin/users/{user_id}
```

除健康档案字段外可提交 `status: 0|1`。设为 `0` 会停用账号并递增令牌版本，现有会话立即失效；
停用用户再次微信登录时返回 HTTP 403。

请求体示例：

```json
{
  "nickname": "李明",
  "phone": "13812340926",
  "gender": "男",
  "age": 56,
  "height_cm": 172,
  "weight_kg": 74,
  "chronic_types": ["hypertension", "diabetes"],
  "medical_history": "轻度脂肪肝",
  "medication": "二甲双胍、氨氯地平"
}
```

后端会校验手机号、年龄、身高、体重、性别、慢病枚举和文本长度，保存后重新计算 BMI，并同步到普通用户端个人资料和健康档案。

### 8.2 管理员查看待审核报告

```http
GET /admin/reports?status=review_pending&page=1&page_size=20
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "items": [
      {
        "id": 601,
        "user_name": "李明",
        "file_name": "体检报告.pdf",
        "status": "review_pending",
        "confidence": 0.92,
        "summary": "空腹血糖、总胆固醇偏高",
        "created_at": "2026-08-18T10:00:00+08:00"
      }
    ],
    "page": 1,
    "page_size": 20,
    "total": 1
  }
}
```

### 8.3 管理员复核报告

```http
PATCH /admin/reports/{report_id}/review
```

请求体：

```json
{
  "status": "completed",
  "review_note": "指标识别正确",
  "indicators": [
    {
      "indicator_name": "空腹血糖",
      "value": 6.8,
      "unit": "mmol/L",
      "reference_range": "3.9-6.1",
      "status": "high"
    }
  ]
}
```

返回：

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "report_id": 601,
    "status": "completed",
    "reviewed_at": "2026-08-18T11:00:00+08:00"
  }
}
```

### 8.4 食物库列表

```http
GET /admin/foods?keyword=米饭&page=1&page_size=20
```

### 8.5 新增食物

```http
POST /admin/foods
```

请求体：

```json
{
  "name": "糙米饭",
  "category": "主食",
  "unit": "100g",
  "calories": 116,
  "sugar": 0.4,
  "fat": 0.9,
  "salt": 0.02
}
```

### 8.6 修改食物

```http
PUT /admin/foods/{food_id}
```

请求体同新增食物。

### 8.7 删除食物

```http
DELETE /admin/foods/{food_id}
```

### 8.8 公告列表

```http
GET /admin/announcements?page=1&page_size=20
```

### 8.9 新增公告

```http
POST /admin/announcements
```

请求体：

```json
{
  "title": "夏季血压管理提醒",
  "content": "高温天气请注意补水，按时测量血压。",
  "is_published": true
}
```

### 8.10 修改公告

```http
PUT /admin/announcements/{announcement_id}
```

### 8.11 删除公告

```http
DELETE /admin/announcements/{announcement_id}
```

### 8.12 批量审核报告

```http
PATCH /admin/reports/batch-review
```

```json
{
  "ids": [601, 602],
  "status": "completed",
  "review_note": "管理员批量通过"
}
```

### 8.13 批量删除食物

```http
POST /admin/foods/batch-delete
```

```json
{
  "ids": [10001, 10002]
}
```

### 8.14 批量更新公告发布状态

```http
PATCH /admin/announcements/batch-publish
```

```json
{
  "ids": [11001, 11002],
  "is_published": true
}
```

三个批量接口均只允许管理员 Token，单次至少1条、最多100条，自动去除重复 ID。返回 `requested_count`、`processed_count`、`processed_ids` 和 `missing_ids`，便于前端展示部分成功结果。

## 9. 后端服务接口与数据关系

### 9.1 MySQL 主要承载

| 数据 | 相关接口 |
| --- | --- |
| 用户账号 `users` | `/auth/*`、`/me/profile` |
| 健康档案 `health_profiles` | `/me/health-profile` |
| 每日记录 `daily_records` | `/daily-records/*` |
| 血压血糖 `vital_records` | `/daily-records/{record_id}/vitals`、`/trends/vitals` |
| 饮食记录 `meal_records`、`food_items` | `/daily-records/{record_id}/meals`、`/admin/foods` |
| 体检报告 `medical_reports`、`report_indicators` | `/reports/*`、`/admin/reports/*` |
| 异常提醒 `health_alerts` | `/alerts/*` |
| 待办模板和快照 | `/daily-task-templates/*`、`/daily-tasks/*` |
| AI 会话 `ai_conversations`、`ai_messages` | `/ai/conversations/*` |

### 9.2 MongoDB 主要承载

| 数据 | 说明 |
| --- | --- |
| `ocr_results` | 保存 OCR 原始文本、页面坐标、置信度、结构化中间结果 |
| `ai_call_logs` | 保存大模型请求、模型名称、token 用量、响应时间、错误信息 |
| `api_request_logs` | 保存接口访问日志，方便排查演示问题 |
| `prediction_snapshots` | 保存预测模型输入、输出、模型版本和解释 |

### 9.3 Chroma 向量库主要承载

| Collection | 用途 |
| --- | --- |
| `health_knowledge` | 三高饮食、血压血糖管理、生活方式建议知识 |
| `indicator_reference` | 体检指标解释、参考范围、异常风险解释 |
| `user_health_memory` | 用户长期健康摘要，用于 AI 个性化回答 |

## 10. 后端开发顺序建议

第一阶段先完成能支撑前端演示的接口：

1. `GET /daily-records/today`
2. `GET /daily-records?date=...`
3. `GET /daily-records/calendar`
4. `GET /daily-records/{record_id}/tasks`
5. `PATCH /daily-tasks/{task_id}`
6. `PUT /daily-task-templates/current`
7. `GET /me/profile`
8. `PUT /me/profile`
9. `PUT /me/health-profile`
10. `POST /reports/upload`
11. `POST /reports/{report_id}/recognize`
12. `GET /reports/{report_id}/progress`
13. `GET /ai/conversations`
14. `POST /ai/conversations/{conversation_id}/messages`

本地识别、预测和资料检索由后端完成。外部大模型、MongoDB 和 Chroma 不属于当前运行依赖。
