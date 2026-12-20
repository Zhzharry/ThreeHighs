# 接口契约验收

在项目根目录安装 backend/requirements-test.txt 的依赖。在 backend 目录执行以下命令。

~~~powershell
..\.venv\Scripts\python.exe -m pytest integration_tests -q -s
~~~

test_all_api_contracts.py 使用临时 SQLite，结束时对照 Flask 实际注册的 HTTP 方法和路由，自动检查是否均有成功响应。自动 OPTIONS 和 HEAD 不计入。

在项目根目录执行 powershell -NoProfile -ExecutionPolicy Bypass -File tools/verify-docker.ps1，可在独立 MySQL、Redis 和 Gunicorn 环境执行相同流程，另含合法跨域预检、授权、并发读取、Linux 图片识别和退出后的 401。详见 [复现说明](../../docs/验收说明.md)。
