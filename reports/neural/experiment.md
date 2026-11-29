# 实际运行实验报告

环境：{'python': '3.12.7', 'platform': 'macOS-15.5-arm64-arm-64bit', 'processor': 'arm64', 'dependencies': {'fastapi': '0.165.0', 'faiss-cpu': '1.16.0', 'rank-bm25': '0.2.2', 'numpy': '1.26.4', 'streamlit': '1.67.0', 'httpx': '0.27.0', 'pytest': '9.2.0'}}

实际检索模式：['neural']；抽取模式：rules。

本报告由 scripts/run_experiment.py 自动生成。合成样本仅验证工程链路；不能外推真实工业准确率。

## 业务统计

|指标|实测值|
|---|---|
|documents|10|
|extracted_fields|57|
|schema_slots|63|
|review_fields|6|
|changes|6|
|conflict_alerts|4|
|anomaly_count|7|
|document_parse_mean_ms|2.0166|
|version_mean_ms|4471.0994|
|version_p95_ms|5686.2642|
|retrieval_total_ms|6.5468|
|extraction_total_ms|2.0090|
|faiss_bytes|117141|
|elapsed_seconds|54.1950|

根因候选分布：{"原始文档缺陷": 4, "证据不足": 3}

## 独立标签对照

{"tp": 6, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "false_positives": [], "false_negatives": []}

标签仅覆盖常规文档异常；不含版本变更缺审批和受控注入。精确率/召回率按产品、版本、字段、原因和错误码组成的集合计算。

## 故障注入（与正常业务统计隔离）

- retrieval_drop / voltage：recall_miss
- rerank_drop / max_power：rank_or_threshold_loss
- hallucination / max_power：unsupported_proposal

## 性能口径与限制

单文档均耗时是解析与保存时间；版本耗时包含同版所有文件的建索引、检索、抽取、审计，不混称单文档端到端耗时。召回计时不含索引/模型预计算，模型成本计入 index_ms。p95是小样本最近秩统计，无负载稳定性代表性。

offline/offline_degraded并未运行真实Embedding和CrossEncoder；只有neural才说明真实模型成功运行。规则抽取不是大模型，故障注入不能估算模型幻觉率。

自动归因使用同一Schema解析器作为交叉检查，存在共同盲区；未发现异常不能证明硬件参数正确。

## 端侧可行性

IndexFlatIP float32向量主体约 N×d×4 字节：384维、1万片段约15.36MB，10万片段约153.6MB；尚未包含元数据、BM25、模型权重、运行时和多版本重复索引。详见 docs/09_edge.md。当前实测为笔记本CPU，未在嵌入式板卡测量，不能宣称端侧延迟达标。

自动归因存在误报和漏报。本系统仅为预审辅助工具，不能替代工程师人工终审。
