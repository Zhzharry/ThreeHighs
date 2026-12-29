# V2.1 算法来源与许可清单

以下按接入优先级排列。版本指本次使用的运行包、模型修订或参考源码提交。表内链接可直接定位原作者、原文或本地实现。保留本目录和原包自带的版权、许可及 NOTICE 文件。

|序号|项目与上游依据|许可证原文|本项目的使用方式和改动|
|---|---|---|---|
|1|[RapidFuzz 3.14.3](https://github.com/rapidfuzz/RapidFuzz/tree/v3.14.3)|MIT [安装包版本](RapidFuzz-3.14.3.txt) · [上游快照](RapidFuzz.txt)|[食物搜索](../../backend/app/services/nutrition.py)直接调用 fuzz.ratio。保留本项目的别名、单位、候选确认及手动覆盖规则。安装包还列有 Adam Cohen 的署名。|
|2|[Fitness Calc 1.0.1 · one-rep-max.ts](https://github.com/finegym-io/fitness-calc/blob/55d2590a110406de62a10e2896e49f039324afe8/src/one-rep-max.ts)|[MIT](fitness-calc.txt)|[力量计算](../../backend/app/services/strength.py)将 Epley 公式适配为 Python。限制有效次数，单次采用实测，按侧显示并四舍五入。|
|3|[XGBoost 3.1.2](https://github.com/dmlc/xgboost/tree/v3.1.2)|[Apache-2.0](xgboost.txt)|[次日比较](../../backend/app/api/daily/advanced.py)调用 XGBRegressor。个人样本筛选、时间分割、特征和比较规则由本项目实现。|
|4|[SHAP 0.50.0](https://github.com/shap/shap/tree/v0.50.0)|[MIT](shap.txt)|[次日比较](../../backend/app/api/daily/advanced.py)调用 TreeExplainer，验证贡献之和并显示中文特征名、缺测标记。|
|5|[FlagEmbedding](https://github.com/FlagOpen/FlagEmbedding) · [BGE 中文小模型](https://huggingface.co/BAAI/bge-small-zh-v1.5/tree/7999e1d3359715c523056ef9478215996d62a620)|[MIT](FlagEmbedding.txt) · [模型卡](https://huggingface.co/BAAI/bge-small-zh-v1.5/blob/7999e1d3359715c523056ef9478215996d62a620/README.md)|采用官方权重，通过 [导出脚本](../../tools/prepare_models.py)生成 ONNX，取 CLS 并归一化。[本地编码](../../backend/app/services/semantic.py)不依赖全套训练框架。|
|6|[Chroma 1.3.7](https://github.com/chroma-core/chroma) · [发行包](https://pypi.org/project/chromadb/1.3.7/)|[Apache-2.0](chroma.txt)|[语义检索](../../backend/app/services/semantic.py)调用 EphemeralClient，使用余弦距离检索公开示例。[检索层](../../backend/app/services/retrieval.py)先限制用户和日期，再融合排序。|
|7|[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) · [SLANet_plus](https://huggingface.co/PaddlePaddle/SLANet_plus/tree/bae6e5f8c3c4e7da0c0b7639fdf3228fe76184e2)|[Apache-2.0](PaddleOCR.txt) · [模型卡](https://huggingface.co/PaddlePaddle/SLANet_plus/blob/bae6e5f8c3c4e7da0c0b7639fdf3228fe76184e2/README.md) · [PaddlePaddle 3.2.2](paddlepaddle.txt)|通过 [Paddle Inference](../../backend/app/services/table_worker.py)运行官方表格结构模型。本地实现预处理、标签解码、[文字框归行](../../backend/app/services/table_layout.py)和复核，保留原 RapidOCR 文字识别。|
|8|[API Diet Optimizer · solver.py](https://github.com/espin086/api-diet-optimizer/blob/d6f814b1be8922b53918e5e52052cfa159d6df0e/src/stigler/core/solver.py)|[MIT](api-diet-optimizer.txt)|[配餐求解](../../backend/app/api/nutrition/optimizer.py)借鉴 Stigler 约束建模，自行使用 [SciPy HiGHS](https://docs.scipy.org/doc/scipy/reference/optimize.linprog-highs.html) 实现整数克数、热量偏差、蛋白质下限、盐上限和显示精度复验。未运行上游 API。|
|9|[GymCoach · progression.ts](https://github.com/gymcoach-app/gymcoach/blob/b88d46055df16e87cc40b94d2726ea4db47ef59c/lib/progression.ts)|[MIT](gymcoach.txt)|[力量计算](../../backend/app/services/strength.py)改写双进阶规则，以最高负重组为工作组，结合主观用力程度估计余力。未引入固定加重值及上游用户系统。|
|10|[GluPredKit · MAE](https://github.com/replicahealth/GluPredKit/blob/78ca44e7dde83d34d1643120b8da4aa6a31bdda6/glupredkit/metrics/mae.py) · [RMSE](https://github.com/replicahealth/GluPredKit/blob/78ca44e7dde83d34d1643120b8da4aa6a31bdda6/glupredkit/metrics/rmse.py)|[MIT](GluPredKit.txt)|[血糖回测](../../backend/app/api/daily/advanced.py)移植两项误差计算，统一使用 mmol/L。手工日测没有连续血糖仪采样密度，未引入其连续血糖训练管线。|

## 复核与交付

- 运行环境见 [基础依赖](../../backend/requirements.txt)、[模型运行依赖](../../backend/requirements-intelligence.txt) 与 [转换工具依赖](../../backend/requirements-model-export.txt)。两份模型的原始文件校验值见 [SHA-256 清单](../../tools/model-sources.sha256.json)，下载脚本固定提交并校验 12 个文件。模型卡保存在本地各模型目录的 README.md，权重和用户数据均不提交到仓库。
- V2.1 的新增工作包括前后端交互、用户隔离、配餐草稿和回读、时间回测、解释展示、授权范围内的检索融合、报告复核与失败处理。应将这些改动与上游库、模型权重、公式、参考实现分别列示。
- 本清单覆盖本次十个项目。发布安装包时还应依据实际构建物保留 SciPy、ONNX Runtime、RapidOCR 等基础及间接依赖附带的许可和声明。食物数据来源另见 [营养数据依据](../营养数据依据.md)。外部 DeepSeek 服务未随软件分发。
