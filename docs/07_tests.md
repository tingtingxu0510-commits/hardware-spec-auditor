# 7. 测试与实验复现

```bash
python -m scripts.generate_dataset
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q --junitxml=reports/tests.xml
python -m scripts.run_experiment > reports/run_stdout.json 2> reports/pipeline.jsonl
```

使用模块入口运行（python -m），保证项目根包正确导入。实验使用独立临时数据库，不污染工作台里的文档与历史报告。输出 quality_report.json、bad_cases.json、fault_injection_cases.json、experiment.md；报告含真实环境、耗时、FAISS文件大小、异常分布及独立标签对照。

测试矩阵：单位转换与量纲错误、温区边界、IP格式、接口去重；原文绑定和产品/版本隔离；同版冲突；正常迭代和未审批变更；新增/删除可见性；缺证拒答；重复导入；作废/新材料/配置变化失效；统计去重；神经超时降级；模型失败和伪造引用；DOCX表格和扫描PDF拒收；HTTP后台批次/局部失败/重启中断/大小限制；Streamlit六个工作区渲染。

不能将小规模固定模板的6个标签全命中包装成工业准确率100%。故障注入证明保护逻辑在预设故障下可触发，不证明现实故障归因准确。性能报告明确区分解析、索引/模型、召回、抽取和版本总耗时。
