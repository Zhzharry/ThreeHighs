# 问题、根因与复核台账

路径相对项目根目录，app/ 对应 backend/app/，pages/ 对应 frontend/miniprogram/pages/。使用函数名定位，避免格式化改变行号。P0 指可能导致私有数据泄露、身份错误、记录损坏或把样例当成测量；P1 指主流程错误、不可用或不可重复；P2 指性能、文档和维护。修复结论限定于列明的测试范围。审查中发现的组合缺陷单列，不能全部归因于基线。

|编号和优先级|定位与证据|根因及影响|实际修复与复核|
|---|---|---|---|
|01 P0|app/__init__.py 的 _bootstrap_demo，独立审查两组重启反例|按迁移标记导入时缺少首用户身份核对，演示账号可能覆盖既有账号|导入前检查空库、原有账号与状态。test_review 的重启、缺标记和首用户反例通过|
|02 P0|app/__init__.py、docker-entrypoint.sh，旧版库加载和冷启动|迁移命令提前初始化业务对象，旧表少列。多 worker 同时播种会争用相同 ID|迁移专用启动标志和结构检查，升级后单进程导入，worker 禁用播种。旧版 SQLite 升级、全新及已有开发 MySQL 均验证|
|03 P0|app/api/mine/resources.py 的 _public_user，撤回后删除头像反例|资料读取隐藏年龄，但头像变更响应仍带回健康字段|按授权版本统一隐藏，健康 API 设门禁。test_avatar_response_after_withdrawal 等通过|
|04 P0|app/__init__.py 的 authenticate_request、app/api/auth、preview/admin.js|管理员角色与用户角色可能混用。原管理退出只清本地存储，旧令牌仍有效|双向角色检查、独立随机会话与 UTC 到期。用户退出递增版本，管理退出删除本会话。测试独立登录、过期和两种 401|
|05 P1|app/api/auth/resources.py、services/wechat_auth.py|空字符串和空类型走不同分支，失败审计缺失，非法资料类型可能引起非预期写入|统一校验与失败事件，测试空值、停用账号和异常请求。客户端 401 清理只影响相同旧令牌|
|06 P0|app/repositories/daily_repository.py 与 task_alert_repository.py|日期回填与当天模板耦合，按当前版本重建会覆盖早期快照，重复生成会丢打卡|用户行锁、日期区间、同名按次匹配、幂等生成。跨年、重名、历史勾选拒绝和 12 请求一致性验证|
|07 P1|pages/daily/index.js 的 applySelectedDate、loadTrendData|固定月份和加载回调无序，快速点回旧区间可能展示错误日期。草稿会跨日|按北京时间生成 42 格日历，前台计时并在返回时复核，序号隔离旧回调。Node 重放闰日、跨年和乱序返回|
|08 P1|app/api/daily/resources.py、pages/daily 的 saveMeal|餐食编辑只回传第一项，非法营养值可能污染汇总|编辑时保留其余食物，后端检查份量、合计、大小和非有限值。test_daily、接口及浏览器测新增编辑删除，原生编辑仍以首项为主|
|09 P0|app/services/forecast.py、daily_repository.update_vital|示例测量与手填值来源不明，重录相同值后若写空标记，重启时又被误排除|demo_fields 记录逐字段来源，空数组标识明确重录。旧值兼容推断限指定账号。test_forecast 和重启测试通过|
|10 P0|app/services/forecast.py、task_alert_repository.py|为缺测生成零或填补样例可导致虚假趋势和提醒，稀疏序列不足以作逐日变化判断|空日保留 null，按字段控制样本与时效，预测保留水平估计。部分录入、无样本、日期穿越和合成回放测试通过|
|11 P0|app/services/report_files.py、report_indicators.py|演示进度与固定提取值没有文件证据，扫描件可能无文字，错误截断数值会误导|本机解析 PDF 和图像，检查页数、内容、像素和路径。真实合成 PNG、PDF、错误文件、读数边界和无引擎测试通过|
|12 P0|app/repositories/report_repository.py 的 confirm 和 review|状态检查与更新分开，结果可反复覆盖，未判定指标曾被当成正常|条件状态更新、人工整组纠正、未知标记阻止用户与管理审核通过。test_reports 和 test_missing_manual_status_needs_review 通过|
|13 P0|app/services/rag_demo.py 的 _sources|草稿公告、未确认报告、他人记录或禁用的私人上下文不应参与采样|按所有者和发布状态过滤，关闭上下文时不读私人表。test_rag、跨用户导出、驳回后问答均通过|
|14 P2|app/repositories/ai_repository.py、rag_demo.py|全量构造候选对象，逐会话读取末条消息，随记录数放大|按来源计数和定位，最近消息合并查询。万条对象数 10000 降至 3，会话查询数 22 降至 2。小表成本上升见实验记录|
|15 P1|pages/mine、consent、ai 及 services/api.js|头像、资料和健康字段分开提交，网络失败或重登录可能覆盖用户输入|遮盖手机号，保存状态依据实际差异，保留失败的修改和会话输入。test-profile.cjs 四组与浏览器流程通过|
|16 P1|app/api/mine/resources.py 的 MeAvatarResource|只依赖上传 MIME 会拒绝无 MIME 的有效 PNG，伪装的内容也需校验|按允许扩展名与实际解码、限制像素及字节、去元数据并转 JPEG。首次 HTTP 失败，改后在 Docker 及内容损坏用例通过|
|17 P1|app/api/admin/resources.py、reference_repository.py|错误类型、外键指向用户 1、无效数值或部分更新造成错误归属和脏数据|系统公告作者允许空值。管理端校验与数据库事务、审核状态复查、用户手机号遮盖。两类首用户公告测试和管理契约通过|
|18 P1|docker-compose.yml、tools、backend/pytest.ini|旧端口占用，测试依赖已有库，集成目录遗漏，网页脚本操作真实授权存在副作用|独立项目名及回环端口，测试用临时库，微信冒烟改为只读，实际成功响应对照路由。覆盖 68/68，两个退出均拒绝旧令牌|
|19 P2|docs、tools/export_schema.py、build_materials.py|旧计划中的向量库和大模型、示例接口与实际行为不一致，难以保证材料对应源码|生成运行清单、说明书、页码映射和哈希，历史资料加注。实际应用不包含外部模型推理与向量服务|

尚未关闭的外部验证事项与剩余风险见 [综合报告](FINAL_REPORT.md) 第十一至十四节。
