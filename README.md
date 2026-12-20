# 三高健康管理微信小程序 V1.0

[本地验收与复现](docs/验收说明.md) · [研发报告](project_optimization/FINAL_REPORT.md) · [申报材料核对](docs/软著/申报核对清单.md)

启动 Docker Desktop，进入项目根目录。开发脚本使用单独的 threehighs-validation 项目，首次启动下载镜像和本地 OCR 依赖。

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\启动开发环境.ps1
~~~

- [网页预览](http://127.0.0.1:18088/) 和 [管理端](http://127.0.0.1:18088/admin.html) 均使用 [本地 API](http://127.0.0.1:15000/api/v1/health)。开发默认管理账号 admin，密码 admin123。开发环境模拟微信身份，仅用合成数据。
- 微信开发者工具选择“小程序 → 导入”，选本项目根目录，确认 project.config.json 指向 frontend/miniprogram/。模拟器默认访问本机 15000。真机需要可访问的 HTTPS 后端和微信端配置。
- 停止时运行 powershell -NoProfile -ExecutionPolicy Bypass -File .\停止开发环境.ps1，保留数据卷。请勿与旧 8088 端口的环境混用。

## 目录

|位置|用途|
|---|---|
|frontend/miniprogram/pages|每日记录、AI、我的和授权相关页面，以 app.json 注册表为准|
|frontend/miniprogram/config、services、assets|开发与发布地址、接口封装、静态资源。图表组件在 ec-canvas|
|frontend/preview|浏览器预览及管理员页面，独立前端实现|
|backend/app/api|按页面和功能分包的 Flask-RESTful 资源|
|backend/app/models、repositories、services|数据表、数据访问与业务逻辑|
|backend/migrations|Alembic 迁移，启动时按顺序执行|
|backend/tests、backend/integration_tests、tools|模块测试、接口契约、浏览器与编译检查、打包及制版脚本|
|docs|[接口说明](docs/api.md)、[68 个接口与实现](docs/接口路由清单.md)、[数据库设计](docs/数据库设计.md)、[20 张表](docs/数据表清单.md)|
|output/demo、output/pdf|合成演示文件、软著源程序和说明书草稿|
|project_optimization|问题台账、独立审查、实验和验收日志|

实际运行使用 MySQL、Redis、Flask、Gunicorn 和独立网页预览。识别由本地 RapidOCR 和 pypdf 完成。问答按需求返回数据库首条、末条和中间随机资料。趋势预估为加权水平，仅供记录参考。未启用远程大模型、MongoDB 或向量检索。发布前请完成真实身份、权限、域名、隐私及设备验收。没有使用医疗数据验证诊断或治疗效果。

## 交付复查

在有 Git 记录的工作区内执行 tools/package_project.py 生成 dist/ThreeHighs-V1.0.zip 和校验值。工具会比对取材文件和两份 PDF 的散列。修改纳入取材的文件后应先重跑 tools/build_materials.py，并核对手工记录的页码和行数。压缩包不含仓库历史、本地环境、旧截图和用户数据。
