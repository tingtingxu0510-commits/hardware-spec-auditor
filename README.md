# 产品规格单智能校验平台

面向硬件测试、质检和文档维护工程师的本地预审系统。核心是批量结构化抽取、跨版本参数比对、冲突检测和证据根因审计。参数查询只是附属能力，不提供聊天机器人。

> 自动归因存在误报和漏报。系统仅辅助预审，不能替代工程师人工终审；没有发现异常，不代表硬件参数正确或产品通过质量认证。

## 1. 业务需求与产品定位

硬件迭代后，规格书、测试说明和修订说明分散在多个版本中。工程师不仅需要发现“参数不一样”，还需要判断是正常迭代、源文档矛盾、召回漏证据，还是模型编造。普通RAG问答难以提供字段级可追溯性，也容易把回答质量误当成文档质量。

本系统以产品+版本为处理单元，将每个确定参数绑定到文档原始行、页码和行号；保留每阶段轨迹；输出待复核异常和版本报告。详见 [业务需求](docs/01_business.md)。

## 2. 整体架构、数据流和取舍

```mermaid
flowchart LR
  A[Streamlit 文档/版本/批任务] --> B[FastAPI]
  B --> C[文档解析/清洗/版本快照]
  C --> D[(SQLite + 原文件)]
  C --> E[版本隔离索引]
  E --> F[BM25 + Embedding/FAISS]
  F --> G[RRF + CrossEncoder]
  G --> H[Schema抽取与证据约束]
  H --> I[原生根因审计]
  D --> I
  I --> J[双版本归一化比对]
  J --> K[预审报告/坏case/统计]
```

- 单版本所有有效文件共同处理，避免漏掉规格书与测试说明之间的矛盾。
- 原文件、活跃文档集合和配置参与快照指纹；上传、作废或配置改变后，旧报告标记过期并禁止用于新比对。
- 独立FAISS索引保证版本隔离，代价是重复存储和重新建索引。IndexFlatIP便于解释、支持精确近邻，但大规模线性扫描慢。
- BM25处理型号、单位和精确词；Embedding补充语义，RRF融合不同尺度的排序；CrossEncoder只重排候选，增加内存与推理成本。[官方用法](https://www.sbert.net/docs/cross_encoder/usage/usage.html)
- 默认规则抽取保证可复现，同时提供本地OpenAI兼容模型适配。任何模型候选都必须通过原文、引用ID、规范值及单位校验；失败返回待复核。
- 审计扫描同版本全量原文并对照召回与抽取。它仍与抽取共享解析器，存在共同盲点，不等于独立真值。
- 单worker后台批次与SQLite适合笔记本；不支持多进程并发协调。神经模型每版本独立进程，硬超时可终止，但需反复加载权重。

完整职责和代价见 [架构文档](docs/02_architecture.md)。

## 3. 目录、依赖清单与YAML配置

```text
backend/                 FastAPI与流水线
  layers/documents.py    文档与版本
  layers/retrieval.py    BM25、Embedding、FAISS、重排
  layers/extraction.py   Schema、单位、模型适配
  layers/comparison.py   跨版本校验
  layers/audit.py        根因候选与统计
frontend/app.py          Streamlit工作台
config/settings.yaml    离线集成基线
config/neural.yaml      真实多语言Embedding/CrossEncoder
scripts/                数据构造、模型下载、导入、全流程实验
datasets/               多产品、多版本规格及独立标签
tests/                  单元、集成、HTTP、前端测试
reports/                实测报告与结构化结果
  neural/               真实神经检索实测
docs/                   设计、启动、端侧、面试题
```

依赖：[基础清单](requirements.txt)、[神经模型清单](requirements-models.txt)、[本次实跑直接依赖版本](requirements-tested.txt)。推荐Python 3.12。Schema、单位映射、范围、top-k、阈值、模型、超时与重试都在 [完整YAML](config/settings.yaml)。

```yaml
retrieval:
  mode: offline  # neural为真实模型；offline绝不冒充语义模型
  top_k: 6
  candidate_k: 16
  rerank: true
  confidence_threshold: 0.45
extraction:
  mode: rules   # 可改为openai_compatible
  timeout_seconds: 30
  retries: 1
```

这只是配置摘录；运行使用完整文件。0.45不是校准置信概率；规则范围是本示例控制器产品族的设置，不能当成工业通用标准。模型revision已固定，避免远端同名模型更新后悄悄改变索引语义。

## 4. FastAPI后端代码

入口 [backend/api.py](backend/api.py)，编排 [backend/pipeline.py](backend/pipeline.py)，分层职责见目录。完整接口说明见 [后端文档](docs/04_backend.md)。

```json
{
  "versions": [{"product": "HX-100", "version": "1.0"}, {"product": "HX-100", "version": "2.0"}],
  "comparisons": [{"product": "HX-100", "old_version": "1.0", "new_version": "2.0"}]
}
```

向POST `/jobs`提交上面的请求，得到任务ID；GET `/jobs/{id}/report`获取完整批次报告。每个字段包含value、unit、status、evidence和engine；异常包含根因候选、错误码、解释、原文证据与“待人工复核”状态。故障注入仅供实验内部调用，不暴露给上传接口。

## 5. Streamlit前端代码

[frontend/app.py](frontend/app.py)提供文档上传维护、后台批次、指定两版比对、指标大盘、坏case和附属参数查阅。支持完整报告和坏case JSON下载。界面显示实际运行模式、过期版本和人工终审提示。详细说明见 [前端文档](docs/05_frontend.md)。

## 6. 模拟数据集

[数据集说明](datasets/README.md)与[导入清单](datasets/manifest.json)。包含10份文件、2个产品、9个产品版本：正确样例、两项有依据迭代、同版功耗矛盾、量纲错误、温区颠倒、缺证、999V脏值、等价单位、无修订依据变更以及跨产品隔离样例。

[expected.json](datasets/expected.json)独立标注6个文档异常。[faults.json](datasets/faults.json)单独注入召回遗漏、排序/阈值丢证据和无支撑模型值；正常指标与注入指标分开，不能用受控故障推算真实幻觉率。

## 7. 完整测试与实际流水线报告

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q --junitxml=reports/tests.xml
python -m scripts.run_experiment
python -m scripts.run_experiment --config config/neural.yaml --output reports/neural
```

- [测试输出](reports/tests.txt) / [JUnit结果](reports/tests.xml)
- [离线实测报告](reports/experiment.md) / [完整JSON](reports/quality_report.json)
- [真实神经检索报告](reports/neural/experiment.md) / [完整JSON](reports/neural/quality_report.json)
- [坏case原文](reports/bad_cases.json) / [独立故障注入](reports/fault_injection_cases.json)
- [全链路结构化日志](reports/pipeline.jsonl)

|指标|离线集成基线|真实神经检索|
|---|---:|---:|
|文档数|10|10|
|参数槽位|63|63|
|确定字段|57|57|
|待复核字段|6|6|
|五组比对的变更项|6|6|
|源文档缺陷告警|4|4|
|含比对的异常总数|7|7|
|版本平均耗时（ms）|3.88|4471.10|
|版本p95（ms）|10.19|5686.26|
|FAISS文件总字节|78229|117141|

自动化测试：**40项通过**。正常数据根因分布为源文档缺陷4条、证据不足3条；另有3个独立故障注入实验，分别检出召回遗漏、排序/阈值丢证据和无支撑抽取。

神经实验确实运行了多语言SentenceTransformer、FAISS、BM25及CrossEncoder，没有用哈希向量冒充；抽取仍为规则模式。尚未对真实生成模型进行质量基准评估，已测试其接口适配、超时/非法JSON和无支撑输出拒绝机制。

6个合成文档异常全部匹配独立标签，只能说明这些回归样例通过，不代表工业精度100%。当前样本以固定键值格式为主，两种检索结果相同，尚无法证明神经模型的收益。性能包含每个版本的模型冷启动；召回阶段耗时不含已计入index_ms的模型预计算。全部数据和环境见报告。

## 8. 部署与启动

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --workers 1
```

另开终端：

```bash
source .venv/bin/activate
python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

访问 [工作台](http://127.0.0.1:8501) 和 [API文档](http://127.0.0.1:8000/docs)。用 `python -m scripts.import_demo`导入全部模拟文档并提交批次。

真实模型模式：

```bash
python -m pip install -r requirements-models.txt
python -m scripts.download_models
SPEC_CONFIG=config/neural.yaml python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --workers 1
```

下载只取公开模型，不发送规格资料。权重缓存在runtime/models，业务默认仅本地加载。详细部署、可选生成模型、备份、重启恢复和限制见 [部署文档](docs/08_deployment.md)。

## 9. 局限性、端侧可行性与迭代方向

**已知局限**：规则与审计共享解析器；不同工况下的不同功耗可能误报；固定模板无法代表复杂PDF；扫描件和跨页表格未解决；修订文字不等于真实审批；没有鉴权、租户ACL和人工审批签名；单worker和整批锁限制吞吐；索引每次重建；上传解析尚无完整进程级资源隔离。只适合本机工程基线，不应直接暴露公网。

**端侧约束**：384维float32向量主体约N×384×4字节，10万条约153.6MB，还未计入证据、BM25、模型权重和运行时。[FAISS存储开销依据](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes) 设备优先保留已审参数包、原文证据和规则；BM25优先于完整神经链路；Embedding视内存选择；CrossEncoder、生成抽取和复杂解析通常留在工作站。详见 [端侧专章](docs/09_edge.md)。尚无嵌入式板卡实测，不承诺端侧时延和内存达标。

**后续迭代**：真实产品族标注与盲测 → 多工况Schema和表格解析 → 人工复核状态机/PLM审批 → 不可变快照任务和持久队列 → 常驻有界模型worker与索引缓存 → 目标板卡的RSS、p95延迟、功耗和断电更新实验。先解决数据与一致性，再扩展规模。

## 10. 面试深挖题与解释

[20道完整题目与参考解释](docs/10_interview.md)，涵盖版本一致性、作废/快照、多进程风险、召回与幻觉归因、审计共同盲区、正常迭代识别、统计去重、批量瓶颈、硬超时与HTTP超时差别、端侧裁剪和真实评估方法。
