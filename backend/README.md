# 后端开发

入口 run.py，应用工厂 app/__init__.py。接口按 auth、daily、reports、ai、mine、admin 和 health 分目录，路由统一在 app/api/__init__.py 注册。数据访问在 repositories，模型在 models，识别、估计和问答抽样逻辑在 services。demo_store 为保留兼容的业务入口。

优先从根目录使用启动开发环境.ps1。Docker 在创建 Gunicorn 工作进程前执行迁移，按配置导入演示数据。独立运行 run.py 的默认端口为 5000，和脚本映射出的 15000 不同。请勿将本地演示密码、模拟微信身份或 SQLite 配置用于生产。

- [运行和复现](../docs/验收说明.md)
- [接口索引](../docs/接口路由清单.md)
- [表结构](../docs/数据表清单.md)
- [全流程测试](integration_tests/README.md)
