> 合并后增加 unknown 状态，缺少标记和参考范围时必须人工核对。以下记录为首次实现，最新行为详见接口说明。 参见 [最终报告](FINAL_REPORT.md)。

# ThreeHighs 报告模块

## 前端协议

沿用 /api/v1/reports 路由。用户身份取自已认证会话。未开启鉴权的本地演示环境沿用用户 1。上传、查询、编辑、确认和删除均按用户隔离。

| 请求 | 结果 |
| --- | --- |
| POST /upload | multipart 的 file 必填，source、report_date 可选。返回 report_id、file_name、file_type、status=uploaded、progress=0 |
| POST /{id}/recognize | 同步处理 uploaded 或 failed，返回 report_id、status、progress、message |
| GET /{id}/progress | 只读。处理期间可见 recognizing 10、extracting 70。review_pending 100 或 failed 100 停止轮询 |
| GET /{id}、GET /{id}/indicators | 详情的 summary 含提示。指标值为字符串，单位、参考区间和置信度可为空 |
| PUT /{id}/indicators | 全量保存 1 至 100 项，允许 uploaded、failed、rejected、review_pending。返回指标数组，状态转 review_pending 100 |
| PATCH /{id} | 提交 action=confirm，可带 review_note。仅待复核且已有指标可确认，转 completed 100 |
| DELETE /{id} | 删除本人的记录、指标和受管文件 |
| GET /history | 沿用分页，返回本人报告 |

手填示例

```json
{"items":[{"indicator_name":"空腹血糖","value":"5.41","unit":"mmol/L","status":"normal","risk_level":"low"}]}
```

- 识别业务失败返回 HTTP 200、code=0、data.status=failed。展示 data.message，允许手填或重试。不要仅凭 HTTP 200 显示识别成功。
- 内容、日期、手填格式错误返回 400。报告不存在或不属于当前用户返回 404。状态冲突返回 409。管理员单条审核要求 review_pending，批量跳过非待审报告。
- 测试请用有效文件。新库初始化跳过内置 demo-report.pdf 和关联指标，不依赖固定 ID 601。未迁移或清理任何存量数据。

## 识别边界

- backend/requirements-ocr.txt 列出 Pillow、pypdf 和可选 rapidocr-onnxruntime。前两者用于校验对应格式。缺少图片 OCR 时，合法图片仍可上传和手填。无需外部识别服务。
- 文件上限 10 MiB，另受应用请求大小配置限制。静态 JPG、PNG、WEBP 最多 2000 万像素。未加密 PDF 最多 30 页、15 万字符。扫描 PDF 请转图片或手填。
- 只提取同一行内能够匹配的常见三高指标，复杂表格、模糊图像及跨行字段可能漏读。图片 confidence 是保留的文字框识别分数均值，PDF 和手填为空。不会保存 OCR 全文。
- 仅根据原文箭头、标记或参考区间判断高低。现有数据库无未知状态，缺少依据时 normal 仅表示未检出异常标记。risk_level 是兼容字段。前端应提示核对原件，避免显示为医学结论。
- 同步请求会占用工作进程。若进程异常终止，处理中状态可能保留，可删除后重新上传。文件删除若在数据库提交后遇到系统错误，接口返回 500 并记录清理失败。

## 验证

在 backend 目录执行 `../.venv/Scripts/python.exe -B -X utf8 -m pytest tests/test_reports.py -p no:cacheprovider -q --tb=short`，12 项通过。仅用内存 SQLite 和 pytest 临时目录。包含 reportlab 生成的真实文本 PDF、Pillow 绘制的 PNG 经本地 RapidOCR 识别、失败与重试、用户隔离、管理员审核、状态保护和文件清理。未运行共享旧测试。
