# 3. 项目目录、依赖与配置

```
backend/
  api.py             FastAPI、后台批任务
  config.py          YAML校验、配置指纹
  store.py           SQLite持久化
  pipeline.py        编排与一致性
  model_worker.py    有界模型调用子进程
  layers/
    documents.py     文档解析与版本元数据
    retrieval.py     BM25 / FAISS / CrossEncoder
    extraction.py    Schema解析与模型约束
    audit.py         根因候选与统计
    comparison.py    单位归一后的版本比对
frontend/app.py       Streamlit 工作台
config/settings.yaml 单一配置入口
datasets/            合成规格及独立标签、抽取故障注入
scripts/             数据构造、全链路实验
 tests/              单元、集成、API与界面测试
docs/                按交付顺序排列的设计、部署和面试文档
reports/             实跑统计、JSON和坏case
runtime/             本地运行数据（不提交）
```

Python 3.12推荐。基础依赖见 requirements.txt；真实语义模型额外安装 requirements-models.txt。关键配置全文见 config/settings.yaml。offline 使用哈希字符向量和词面重排，实际运行 FAISS 和 BM25，但不冒充神经模型。neural 使用 SentenceTransformer 和 CrossEncoder，需要预先下载模型并设置 local_files_only，默认不发送规格内容到远程服务。抽取模型 endpoint 可指向本地服务，外部服务涉及资料保密，应由部署者自行配置。

阈值0.45只是合成数据起点，不是工业验收阈值；上线必须按产品族标注验证集进行标定。规则范围仅为本样例24V控制器族的配置，不是通用电气标准。
