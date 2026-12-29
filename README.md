# 三高健康管理微信小程序 V2.1

[算法集成测试报告](docs/V2.1算法集成测试报告.md) · [十个开源项目与许可证](docs/third-party/README.md) · [接口参数](docs/api.md) · [复测脚本](tools/run-v21.ps1)

新增入口在每日记录的「饮食」「趋势」「报告」、运动的「力量估算与围度」和 AI 的「结合个人记录」。既有 SQLite 预览数据目录沿用 V2.0，无新增表。

### 首次安装算法环境

Windows 项目根目录下使用 Python 3.12。已有本次准备好的 .venv 和 backend/storage/models 时可直接启动预览。新机器先执行以下步骤，已有虚拟环境可跳过第一行。

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-test.txt -r backend/requirements-model-export.txt
.\.venv\Scripts\python.exe tools/prepare_models.py
.\.venv\Scripts\python.exe -X utf8 tools/local_algorithms.py --check
~~~

首次准备从固定修订下载模型并校验 SHA-256，后续可加 --offline 离线校验和重新导出。常规启动无需重复导出。Docker Compose 使用相同模型目录的只读挂载，先在宿主机准备模型，再执行 docker compose up -d --build。可设置 ENABLE_SEMANTIC=0 或 ENABLE_TABLE_OCR=0 单独禁用语义检索或表格复核。模型缺失时保留关键词查询与原 OCR。模型权重、密钥和用户数据不进 Git。

### 恢复模拟月报数据库

[下载 SQLite 副本及两份模拟 PDF](demo/month-preview.zip) · [恢复脚本](tools/restore_month.py)

副本包含 2026-11-28 至 2026-12-29 的 32 天虚构记录、120 餐、22 次训练、8 个演示会话和 2 份体检报告。登录日志、设备路径和密钥不在副本中。请仅在独立测试环境使用。

在新克隆的项目根目录执行以下命令。恢复只使用 Python 标准库，预览需先安装项目后端依赖。

```powershell
python tools/restore_month.py
python tools/local_algorithms.py --month
```

恢复脚本会校验副本和报告，自动修正 PDF 路径。已有 `backend/storage/month-preview` 时会停止并保留原数据。启动后打开 [月报预览](http://127.0.0.1:46813/)，在日历选择上述日期。直接运行原月报启动脚本而未恢复副本时，空环境会按当前日期生成新数据。

### 预览与原有 V2.0 资料

[测试报告](docs/V2.0测试报告.md) · [使用与算法说明](docs/V2.0使用与算法说明.md) · [设计说明](docs/软著/软件设计说明书V2.0.md) · [102 个接口组合](docs/接口路由清单.md) · [29 张表](docs/数据表清单.md) · [复测脚本](tools/run-v20.ps1)

双击 **启动V2预览.cmd**，等待页面及 API 自检通过。微信开发者工具请导入本项目根目录。开发版默认连到本机 46813，使用独立 SQLite 测试库。普通预览与月报演示均从后端环境变量加载 DeepSeek 配置。缺少配置时只能查看已有对话，其他页面照常使用。

**DeepSeek 联调**　[检测DeepSeek.cmd](检测DeepSeek.cmd) 向官方对话接口发送最多两条合成米饭问题，可能产生 API 费用。请先配置后端环境变量 DEEPSEEK_API_KEY。如已启动本地预览，先按 Ctrl+C 退出原进程，再运行 [启动V2-DeepSeek.cmd](启动V2-DeepSeek.cmd)。开发版与网页都使用 46813。进入 AI 页，输入“150克米饭热量”，再追问“米饭和杂粮饭有什么区别？”或换个话题。个人记录默认不随智能对话发送，如要查血压，请另行打开“结合个人记录”。本次使用期间可连续问答。每条问题都与本地检索结果一起发给 DeepSeek。无命中时发送空列表。失败时保留问题供重试，不会用本地结果代答。回复与历史不展示用量，后台联调可核对 provider_status 和 total_tokens。

## V1.3 算法资料与兼容流程

[算法与测试报告](project_optimization/v13/FINAL_REPORT.md) · [体检测试样本](output/demo/v13) · [接口约定](docs/api.md)

在「每日记录 → 报告」选择图片、拍照或从聊天文件选择 PDF。先上传，再点击「开始识别」。核对结果、单位、报告参考区间，补齐待核对项后确认。网页预览会在上传后自动开始识别。测试样本均为合成文件。

本地快速验证可使用已安装测试依赖的 Python 3.12 虚拟环境，在项目根目录运行以下命令。此模式只在回环地址提供用户端，使用独立 SQLite 数据库和模拟身份。正式开发栈仍使用下方 Docker 入口。

~~~powershell
.\.venv\Scripts\python.exe -B -X utf8 tools/local_algorithms.py
~~~

服务自检通过后打开 [本地算法预览](http://127.0.0.1:46813/)。请只上传合成测试文件。

## Docker 开发环境


[本地验收与复现](docs/验收说明.md) · [研发报告](project_optimization/v12/FINAL_REPORT.md) · [申报材料核对](docs/软著/申报核对清单.md)

启动 Docker Desktop，进入项目根目录。开发脚本使用单独的 threehighs-validation 项目，首次启动下载镜像和本地 OCR 依赖。

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\启动开发环境.ps1
~~~

- [网页预览](http://127.0.0.1:18088/) 和 [管理端](http://127.0.0.1:18088/admin.html) 均使用 [本地 API](http://127.0.0.1:15000/api/v1/health)。开发默认管理账号 admin，密码 admin123。开发环境模拟微信身份，仅用合成数据。
- 微信开发者工具选择“小程序 → 导入”，选本项目根目录，确认 project.config.json 指向 frontend/miniprogram/。若使用此 Docker 栈，请把 frontend/miniprogram/config/index.js 的 develop 改为 http://127.0.0.1:15000 并重新编译。真机需要可访问的 HTTPS 后端和微信端配置。
- 停止时运行 powershell -NoProfile -ExecutionPolicy Bypass -File .\停止开发环境.ps1，保留数据卷。请勿与旧 8088 端口的环境混用。

## 快速试用 V1.2

在「每日记录 → 饮食」输入「米饭」和「一碗」，查看热量和其他六项。再加一行「鸡蛋面」，选干面或熟面。改份量检查自动重算，指定脂肪为 0 后保存。再去「运动 → 体重与能量」核对。此功能仅在项目后端本地查询。

[使用与接口说明](docs/饮食智能补全.md) · [数据来源和授权](backend/app/data/NOTICE.md) · [营养换算依据](docs/营养数据依据.md) · [V1.1 研发报告](project_optimization/v11/FINAL_REPORT.md)

## 其他功能

1. 进入“运动 → 体重与能量”，按日记录体重、身高、腰围与体脂，设置目标。体重图按自然日计算七日均值，空白日不填零。
2. 进入“训练”，从 46 个动作中选高位下拉。双侧独立器械每侧 40 kg、每组 8 次，复制成四组并标记完成，容量为 2,560 kg。单配重栈请选择总重量，按同样数字应为 1,280 kg。历史可按日期和动作回查。
3. 在每日记录或运动页进入三高监测，按时段记录血压、脉搏、血糖及血脂。单日、7 天、30 天、90 天均可查看。估算热量与读数对照仅用于回顾。
4. 版本更新后请重新阅读授权内容。试用环境可能包含合成餐食，请先核对。开发演示账号不可用于存放真实健康数据。

[运动与多次测量接口](docs/运动与监测接口.md) · [计量方式和热量估算](docs/training.md) · [三高指标来源](docs/monitoring.md) · [V1.0 历史报告](project_optimization/FINAL_REPORT.md)

## 目录

|位置|用途|
|---|---|
|frontend/miniprogram/pages|每日记录、运动、三高监测、AI、我的和授权相关页面，以 app.json 注册表为准|
|frontend/miniprogram/config、services、assets|开发与发布地址、接口封装、静态资源。图表组件在 ec-canvas|
|frontend/preview|浏览器预览及管理员页面，独立前端实现|
|backend/app/api|按页面和功能分包的 Flask-RESTful 资源|
|backend/app/models、repositories、services|数据表、数据访问与业务逻辑|
|backend/migrations|Alembic 迁移，启动时按顺序执行|
|backend/tests、backend/integration_tests、tools|模块测试、接口契约、浏览器与编译检查、打包及制版脚本|
|docs|[接口说明](docs/api.md)、[85 个接口与实现](docs/接口路由清单.md)、[数据库设计](docs/数据库设计.md)、[26 张表](docs/数据表清单.md)|
|output/demo、output/pdf|合成演示文件、软著源程序和说明书草稿|
|project_optimization|问题台账、独立审查、实验和验收日志|

实际运行使用 MySQL、Redis、Flask、Gunicorn 和独立网页预览。V1.3 支持本地 RapidOCR、PDFium 扫描件识别、pypdf 文字层提取、滚动验证预测和本地相关性检索。当前 AI 对话依赖 DeepSeek。发布前请完成真实身份、权限、域名、隐私及设备验收。没有使用医疗数据验证诊断或治疗效果。

## 交付复查

在有 Git 记录的工作区内执行 tools/package_project.py 生成 dist/ThreeHighs-V1.2.zip 和校验值。工具会比对取材文件和两份 PDF 的散列。修改纳入取材的文件后应先重跑 tools/build_materials.py，并核对手工记录的页码和行数。压缩包不含仓库历史、本地环境、旧截图和用户数据。
