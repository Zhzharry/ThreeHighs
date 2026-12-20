# 三高多次测量接口

所有路径都以 `/api/v1` 为前缀，沿用登录、健康数据授权与 `code / message / data` 响应格式。用户身份取自服务端登录会话。下例为虚构数据。

|方法与路径|用途|成功响应的 data|
|---|---|---|
|GET /monitoring?date=2026-06-01&days=30|按北京时间查询含截止日的连续自然日|含 date、days、entries、stats 的对象|
|POST /monitoring|新增一次手动测量，同一分钟可重复记录|完整条目，HTTP 201|
|PUT /monitoring/{id}|整条替换本人手动记录，未提交的指标和备注会清空|完整条目|
|DELETE /monitoring/{id}|删除本人手动记录|空对象|

## 录入

```json
{
  "date": "2026-06-01",
  "time": "07:05",
  "context": "fasting",
  "systolic_pressure": 120,
  "diastolic_pressure": 78,
  "pulse": 71,
  "glucose": 5.25,
  "note": "晨起"
}
```

日期必填，格式为 `YYYY-MM-DD`，不能晚于北京时间今天。时间为 24 小时制 `HH:mm`，未知可传 null。备注最多 500 字。场景可选 `morning`、`evening`、`fasting`、`postmeal`、`before_exercise`、`after_exercise`、`lab`、`other`，省略或为 null 时采用 `other`。

下表为手动录入的数据校验规则，不用于临床判断。每次至少填写一项，其余可省略或传 null。**同一条记录同时填写两项血压时，收缩压须高于舒张压。**

|指标|单位|录入规则|
|---|---|---|
|systolic_pressure、diastolic_pressure|mmHg|整数，沿用每日记录的 60–260 和 30–160|
|pulse|次/分钟|1–999 的整数|
|glucose|mmol/L|沿用每日记录的 1–40，最多三位小数|
|tc、tg、ldl、hdl|mmol/L|分别对应总胆固醇、甘油三酯、LDL-C、HDL-C，0.001–99.999，最多三位小数|

响应条目包含上述所有字段，缺失的测量值为 null。服务端另外生成 `id`、`source` 和字符串数组 `flags`。提交只读字段、未知字段或不合规数据返回 HTTP 400 和业务码 40001。尝试修改或删除他人、只读或不存在的条目统一返回 HTTP 404 和业务码 40401。

## 查询与统计

`date` 默认今天，`days` 默认为 30，允许 1–90。窗口内完整返回，不分页。默认合并各场景。可使用 `GET /monitoring?days=30&context=fasting` 单独查询空腹测量，或将场景改为 `postmeal` 查看餐后测量。筛选同时作用于明细和统计。

- `entries` 按日期、时间降序排列。时间未知的记录排在同日有时间的记录之后。同一时间手动记录优先，手动记录之间按 ID 降序。并列时的显示顺序不代表实际测量先后。
- `stats` 以八个指标名为键，每项仅统计该指标的非空读数。每次测量各计一次，不按天合并。未筛选时血糖统计可能混合空腹和餐后测量，比较同一场景时请传 `context`。
- `count` 为读数个数，`avg` 为算术平均值，四舍五入至两位小数。`min`、`max` 为最小和最大值。`latest`、`latest_date` 取排序后该指标第一条非空读数及其日期。没有读数时 count 为 0，其余五项为 null。

## 数据来源与标记

|source|ID 与读写权限|合并规则|
|---|---|---|
|manual|正整数，可修改和删除|每条独立保存到 health_readings，不写回每日记录|
|daily|以 daily- 开头，只读|按原日记日期拆成血压 other、空腹血糖 fasting、餐后血糖 postmeal。备注来自原行，单项实际测量时刻无法确认，time 返回 null。剔除日期错位、演示字段和不符合原录入范围的值。旧样例沿用趋势服务的识别规则|
|report|以 report- 开头，只读|仅读取本人已完成的报告及本人指标，场景为 lab，采用报告日期，时间为 null。排除内置示例文件及 demo、sample 来源。按报告合并血脂，同指标重复结果另列|

只纳入名称可识别、代码若存在则匹配、单位明确为 mmol/L 的正数血脂结果。忽略单位不明、mg/dL、不等式和定性结果，不自动换算。原始报告和日记在查询时读取，变动后重新查询即可。

`flags` 仅描述血压缺项、血糖未区分空腹或餐后，以及已确认报告中已有的偏高、偏低、异常标记。空数组表示没有这些标记，不代表医学结论。

## 迁移与验证

修订 `f10000000002` 接在 `f10000000001` 后，创建 `health_readings` 表、用户外键及用户与日期时间联合索引。降级会删除该表及其手动测量数据。测试从 backend 目录运行，使用应用工厂、虚构身份和 SQLite 内存库。

```powershell
../.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests/test_monitoring.py
```
