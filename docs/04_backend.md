# 4. FastAPI 后端

入口 backend/api.py，完整业务实现在 backend/layers/，编排在 backend/pipeline.py。不是代码片段：可以直接启动和测试。

|接口|作用|
|---|---|
|POST /documents|multipart导入；product/version/doc_type/file|
|GET /documents|文档和版本列表|
|PATCH /documents/{id}|active=true/false；保留历史证据|
|POST /jobs|提交多个versions及可选comparisons，202返回任务ID|
|GET /jobs/{id}|持久化进度、错误、运行ID|
|GET /jobs/{id}/report|当前批次完整汇总、字段、证据、指标、比对报告|
|POST /comparisons|指定product/old_version/new_version|
|GET /dashboard|当前有效快照统计；同一版本重跑不重复计数|
|GET /bad-cases/export|JSON下载，附全部原始证据|
|GET /parameters/{product}/{version}|附属查阅，返回stale标记|

字段结果包含 value、unit、status、evidence、engine、duration_ms。证据包含文档ID、产品、版本、页码、行号、原始行raw、清洗文本text、检索分数。错误模型候选保存为proposal，但不会成为确定字段。

正常业务不接受故障注入参数；实验脚本才会调用内部故障入口。外部模型请求有超时、有限重试和严格支撑校验，失败返回待复核。神经检索/重排运行于可终止子进程，失败显式记录降级事件。模型初始化成本目前按版本重复支付；这是简单可靠的硬超时边界与吞吐量之间的取舍。

当前索引每次重建并落盘，业务从数据库有效文档构建快照，尚未实现索引热加载和LRU缓存。持久化索引用于审计复现，不应误解为已经完成大规模向量服务。
