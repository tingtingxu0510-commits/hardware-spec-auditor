# 8. 部署与启动

## 本地离线基线

Python 3.12推荐，在项目根目录执行：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --workers 1
```

另一个终端：

```bash
source .venv/bin/activate
python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

打开 http://127.0.0.1:8501；接口文档 http://127.0.0.1:8000/docs。默认offline配置无需下载模型，可跑真实BM25/FAISS和规则抽取。它是可复现集成基线，不能作为神经检索效果证明。

导入并启动示例批次：

```bash
python -m scripts.import_demo
```

服务运行在单一进程，禁止配置多个uvicorn workers。上传/作废与整批处理共享锁，避免处理中版本集合变化；长批次会阻塞文档修改请求。限制100份文档、10MB单文件、10个排队批次。重启后未完成任务标记interrupted，可重新提交。任务结果/证据保存在runtime；备份时应停止写入并一起保存SQLite、originals和indexes，不能仅复制FAISS。

## 真实语义检索

```bash
python -m pip install -r requirements-models.txt
python -m scripts.download_models
```

将config/settings.yaml的retrieval.mode改为neural（或复制配置文件并用SPEC_CONFIG指定）；缓存目录runtime/models。保持local_files_only=true，避免业务运行时联网取模型。模型冷启动较慢，可调整timeout_seconds。CrossEncoder仅重排RRF候选；开关rerank=false可用于消融对照。失败时降级会写入报告，所有字段标记复核。

## 可选生成模型抽取

启动兼容OpenAI Chat Completions的本地服务，修改extraction.mode=openai_compatible、endpoint和model。若需要认证，将密钥放进SPEC_MODEL_API_KEY环境变量，不写进YAML/日志。没有模型服务时，失败结果为空并标记待复核；不会偷偷用规则抽取充当模型成功。

## 运维边界

仅本机使用；未实现鉴权、租户隔离、文档杀毒、压缩包资源限制、强制进程级解析超时。不适合公网直接运行。HTTP请求超时不能替代推理服务器内部取消；神经检索子进程可以终止，远程生成请求超时后远端可能仍在计算。生产化优先加入受控解析worker和CPU/内存限制，而不是直接扩大并发。
