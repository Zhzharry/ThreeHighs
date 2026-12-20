> 后续已改为显式保存模板和只读历史，编辑首项时携带其余食物。完整套件及独立 MySQL 验收已通过。 参见 [最终报告](FINAL_REPORT.md)。

# 每日记录与当日待办回归

依据 `docs/api.md` 第 4 节和 `docs/数据库设计.md` 第 4.3–4.5、4.9–4.12 节。按项目补充要求，模板 PUT 必须显式传入北京时间今天的 `effective_date`。接口与获取写锁后均调用共享的 `today_str()` 校验。跨日请求返回 400。

## 行为

- 既有历史记录只读快照。补录通过 POST 显式创建，重复创建返回 409。首次打开今日记录按需生成待办，没有新增定时任务。新记录无评分、无小结内容、无体征行，不写入演示指标。
- 同日相同模板重复提交复用版本。有变更时保留同名任务的 ID、完成状态和原时间，重名按顺序逐个匹配。同日多个版本以最高版本号为准。补录更早日期时，默认模板截止到后续版本生效前一天。
- 手动生成核对记录归属和日期，已有快照返回 generated_count 为 0。体征与本人提醒一并提交。写操作使用 MySQL 用户行锁或 SQLite BEGIN IMMEDIATE 保护并发创建和更新。
- 饮食新增和编辑共用校验，检查结构、非负有限数值、餐次合计和明细字节数。营养汇总依赖餐次已存的四个营养列，旧数据如仅有 food_text 且营养列为空，需要另行核对。
- 不计共享鉴权查询，已有今日记录读取 5 条 SELECT，月历 1 条，饮食列表含归属检查 2 条。测试通过 SQLAlchemy 事件计数。

## 验证

在 backend 使用项目根虚拟环境，新增用例可单独执行。

```powershell
& ../.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests/test_daily.py
```

14 项新增用例和 9 项既有 daily、meal、vital、alert 相关用例合跑，23 项通过。合跑时在测试进程内将 DATABASE_URL、UPLOAD_FOLDER 指向临时目录，使用 SQLite、NullPool、内存限流与模拟登录。请勿对默认数据库直接执行旧冒烟测试。未连接真实数据库，MySQL 行锁未实测。早期额外运行的跨模块 remaining_repositories 测试在报告数量断言处失败，未计入上述 23 项。

## 需前端配合

`frontend/miniprogram/pages/daily/index.js` 中的 queueTaskTemplateSync 应在排队时固定日期和任务列表，切日时取消旧定时器，历史日禁用模板编辑并处理跨日 400。editMeal 和 saveMeal 目前编辑时只取第一项、提交单元素 foods，会覆盖同餐其他食物，需保留完整列表。此次未改前端。
