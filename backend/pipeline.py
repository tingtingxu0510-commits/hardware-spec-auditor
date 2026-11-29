import copy
import threading
import time
import uuid
from pathlib import Path
from backend.config import load_config, fingerprint, ROOT
from backend.store import Store
from backend.logging import event
from backend.layers.documents import DocumentManager
from backend.layers.retrieval import HybridRetriever
from backend.layers.extraction import Extractor
from backend.layers.audit import audit_field, summarize, DISCLAIMER, anomaly
from backend.layers.comparison import compare


class Platform:
    def __init__(self, config=None):
        self.config = copy.deepcopy(config or load_config())
        self.store = Store(Path(self.config['storage']) if Path(self.config['storage']).is_absolute() else ROOT / self.config['storage'])
        self.documents = DocumentManager(self.store, self.config)
        # 单worker内串行快照/状态变更。跨进程部署不受此锁保护，明确只支持一个API worker。
        self.lock = threading.RLock()

    def snapshot(self, product, version):
        docs = self.store.documents(product, version, active_only=True)
        identity = dict(documents=sorted((d['id'], d['digest']) for d in docs), config=self.config)
        return docs, fingerprint(identity)

    def upload(self, *args):
        with self.lock:
            return self.documents.upload(*args)

    def set_active(self, doc_id, active):
        with self.lock:
            self.documents.set_active(doc_id, active)

    def run(self, product, version, fault=None):
        with self.lock:
            return self._run(product, version, fault)

    def _run(self, product, version, fault=None):
        start = time.perf_counter()
        docs, digest = self.snapshot(product, version)
        if not docs:
            raise ValueError('该产品版本没有有效文档')
        chunks = [c for d in docs for c in d['chunks']]
        run_id = uuid.uuid4().hex
        retrieval = HybridRetriever(chunks, self.config, self.store.root / 'indexes' / fingerprint([product, version])[:20] / digest, run_id)
        extractor = Extractor(self.config)
        fields, traces, anomalies = {}, {}, []
        for field, spec in self.config['schema'].items():
            trace = retrieval.search(field)
            proposal = None
            if fault and fault['field'] == field:
                # 仅内部实验入口，绝不接受API上传文档中的“故障标签”控制执行。
                if fault['type'] == 'retrieval_drop':
                    trace['hits'] = []
                    trace['candidates'] = []
                elif fault['type'] == 'rerank_drop':
                    trace['hits'] = []
                elif fault['type'] == 'hallucination':
                    proposal = dict(value=fault['value'], unit=spec.get('unit'), evidence_ids=[c['id'] for c in trace['hits'][:1]])
            result = extractor.extract(field, trace, proposal)
            anomalies.extend(audit_field(field, spec, result, trace, chunks))
            fields[field], traces[field] = result, trace
        if retrieval.mode == 'offline_degraded':
            for field in fields:
                fields[field]['status'] = 'review'
            anomalies.append(anomaly('*', 'insufficient_evidence', 'retrieval_degraded', retrieval.warnings[0], []))
        report = dict(id=run_id, product=product, version=version, snapshot=digest,
            document_ids=[d['id'] for d in docs], fields=fields, traces=traces, anomalies=anomalies,
            retrieval_mode=retrieval.mode, extraction_mode=self.config['extraction']['mode'],
            warnings=retrieval.warnings, fault_injection=bool(fault), config_fingerprint=fingerprint(self.config),
            metrics=dict(total_ms=(time.perf_counter()-start)*1000, index_ms=retrieval.build_ms,
                         retrieval_ms=sum(x['duration_ms'] for x in traces.values()),
                         extraction_ms=sum(x['duration_ms'] for x in fields.values())), disclaimer=DISCLAIMER)
        for item in anomalies:
            event('alert', trace_id=run_id, field=item['field'], code=item['code'], root_cause=item['root_cause'])
        self.store.save('runs', report, product, version)
        event('audit_complete', trace_id=run_id, anomalies=len(anomalies), metrics=report['metrics'])
        return report

    def latest(self, product, version):
        reports = [r for r in self.store.all('runs') if r['product'] == product and r['version'] == version and not r['fault_injection']]
        if not reports:
            raise KeyError('尚未处理该版本')
        report = reports[-1]
        report['stale'] = self.snapshot(product, version)[1] != report['snapshot']
        return report

    def comparison(self, product, old_version, new_version):
        if old_version == new_version:
            raise ValueError('请选择两个不同版本')
        with self.lock:
            old, new = self.latest(product, old_version), self.latest(product, new_version)
            if old['stale'] or new['stale']:
                raise ValueError('版本文档或配置已变化，请重新运行抽取后比对')
            docs = self.store.documents(product, new_version, active_only=True)
            chunks = [c for d in docs if d['type'] == 'revision' for c in d['chunks']]
            report = compare(old, new, self.config['schema'], chunks)
            self.store.save('comparisons', report)
            event('comparison', product=product, old=old_version, new=new_version, report_id=report['id'])
            return report

    def dashboard(self):
        current = {}
        for r in self.store.all('runs'):
            if not r['fault_injection']:
                current[(r['product'], r['version'])] = r
        runs = [r for (p,v), r in current.items() if r['snapshot'] == self.snapshot(p,v)[1]]
        ids = {r['id'] for r in runs}
        comparisons = {}
        for c in self.store.all('comparisons'):
            if set(c['run_ids']) <= ids:
                comparisons[(c['product'], c['old_version'], c['new_version'])] = c
        stats = summarize(runs, comparisons.values())
        stats.update(documents_total=len(self.store.documents()), documents_active=len(self.store.documents(active_only=True)),
                     stale_versions=len(current)-len(runs), current_versions=len(runs),
                     bad_cases=[dict(**a, product=r['product'], version=r['version'], run_id=r['id']) for r in runs for a in r['anomalies']] +
                               [dict(**a, product=c['product'], version=c['new_version'], comparison_id=c['id']) for c in comparisons.values() for a in c['anomalies']])
        return stats
