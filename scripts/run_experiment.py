"""运行全部样例、双版本比对和独立故障实验，所有数字来自本次运行。"""
import argparse
import importlib.metadata
import json
import platform as system
import statistics
import tempfile
import time
from pathlib import Path
from backend.config import ROOT, load_config
from backend.pipeline import Platform
from backend.layers.audit import summarize


def evaluate(runs, expected):
    observed = {(r['product'],r['version'],a['field'],a['root_cause'],a['code']) for r in runs for a in r['anomalies']}
    expected = {tuple(x) for x in expected}
    tp, fp, fn = len(observed & expected), len(observed - expected), len(expected - observed)
    return dict(tp=tp, fp=fp, fn=fn, precision=tp/(tp+fp) if tp+fp else None, recall=tp/(tp+fn) if tp+fn else None,
                false_positives=sorted(observed-expected), false_negatives=sorted(expected-observed))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config')
    parser.add_argument('--output', default='reports')
    args = parser.parse_args()
    cfg = load_config(args.config)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='spec-experiment-') as tmp:
        cfg['storage'] = tmp
        app = Platform(cfg)
        manifest = json.loads((ROOT/'datasets/manifest.json').read_text())
        doc_times = []
        for d in manifest:
            t = time.perf_counter()
            path = ROOT/'datasets'/d['file']
            app.upload(d['product'],d['version'],d['doc_type'],path.name,path.read_bytes())
            doc_times.append((time.perf_counter()-t)*1000)
        versions = list(dict.fromkeys((d['product'],d['version']) for d in manifest))
        runs = [app.run(p,v) for p,v in versions]
        comparisons = [app.comparison('HX-100',a,b) for a,b in [('1.0','2.0'),('2.0','3.0'),('1.0','5.0'),('1.0','7.0'),('1.0','8.0')]]
        # 受控注入不混进正常抽取指标，也不对外宣称真实模型准确率。
        faults = json.loads((ROOT/'datasets/faults.json').read_text())
        injected = [app.run('HX-100','1.0', fault=fault) for fault in faults]
        stats = summarize(runs,comparisons)
        audit_eval = evaluate(runs,json.loads((ROOT/'datasets/expected.json').read_text()))
        all_times = [r['metrics']['total_ms'] for r in runs]
        stats.update(document_parse_mean_ms=statistics.mean(doc_times), version_mean_ms=statistics.mean(all_times),
            version_p95_ms=sorted(all_times)[max(0, int(len(all_times)*0.95+0.999)-1)],
            retrieval_total_ms=sum(r['metrics']['retrieval_ms'] for r in runs),
            extraction_total_ms=sum(r['metrics']['extraction_ms'] for r in runs),
            faiss_bytes=sum(p.stat().st_size for p in Path(tmp).rglob('*.faiss')),
            elapsed_seconds=time.perf_counter()-started)
        environment = dict(python=system.python_version(), platform=system.platform(), processor=system.machine(),
            dependencies={p:importlib.metadata.version(p) for p in ['fastapi','faiss-cpu','rank-bm25','numpy','streamlit','httpx','pytest']})
        report = dict(environment=environment, configured_retrieval=cfg['retrieval'], summary=stats,
            source_audit_evaluation=audit_eval, runs=runs, comparisons=comparisons, fault_injection_runs=injected)
        (out/'quality_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        cases = [dict(product=r['product'],version=r['version'],run_id=r['id'],**a) for r in runs for a in r['anomalies']]
        cases += [dict(product=c['product'],version=c['new_version'],comparison_id=c['id'],**a) for c in comparisons for a in c['anomalies']]
        (out/'bad_cases.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2))
        (out/'fault_injection_cases.json').write_text(json.dumps([dict(run_id=r['id'],**a) for r in injected for a in r['anomalies']],ensure_ascii=False,indent=2))
        kinds = sorted({r['retrieval_mode'] for r in runs})
        lines = ['# 实际运行实验报告', '', f'环境：{environment}', '', f'实际检索模式：{kinds}；抽取模式：{cfg["extraction"]["mode"]}。',
                 '', '本报告由 scripts/run_experiment.py 自动生成。合成样本仅验证工程链路；不能外推真实工业准确率。', '',
                 '## 业务统计', '', '|指标|实测值|','|---|---|']
        for key,value in stats.items():
            if key not in ('root_causes','disclaimer'):
                lines.append(f'|{key}|{value:.4f}|' if isinstance(value,float) else f'|{key}|{value}|')
        lines += ['', '根因候选分布：' + json.dumps(stats['root_causes'],ensure_ascii=False), '',
                  '## 独立标签对照', '', json.dumps(audit_eval,ensure_ascii=False), '',
                  '标签仅覆盖常规文档异常；不含版本变更缺审批和受控注入。精确率/召回率按产品、版本、字段、原因和错误码组成的集合计算。', '',
                  '## 故障注入（与正常业务统计隔离）','']
        for fault,r in zip(faults,injected):
            lines.append(f'- {fault["type"]} / {fault["field"]}：' + ', '.join(a['code'] for a in r['anomalies']))
        lines += ['', '## 性能口径与限制', '',
                  '单文档均耗时是解析与保存时间；版本耗时包含同版所有文件的建索引、检索、抽取、审计，不混称单文档端到端耗时。召回计时不含索引/模型预计算，模型成本计入 index_ms。p95是小样本最近秩统计，无负载稳定性代表性。', '',
                  'offline/offline_degraded并未运行真实Embedding和CrossEncoder；只有neural才说明真实模型成功运行。规则抽取不是大模型，故障注入不能估算模型幻觉率。', '',
                  '自动归因使用同一Schema解析器作为交叉检查，存在共同盲区；未发现异常不能证明硬件参数正确。', '',
                  '## 端侧可行性', '',
                  'IndexFlatIP float32向量主体约 N×d×4 字节：384维、1万片段约15.36MB，10万片段约153.6MB；尚未包含元数据、BM25、模型权重、运行时和多版本重复索引。详见 docs/09_edge.md。当前实测为笔记本CPU，未在嵌入式板卡测量，不能宣称端侧延迟达标。', '', stats['disclaimer']]
        (out/'experiment.md').write_text('\n'.join(lines)+'\n')
        print(json.dumps(dict(summary=stats, evaluation=audit_eval),ensure_ascii=False,indent=2))

if __name__ == '__main__':
    main()
