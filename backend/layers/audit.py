import json
from collections import Counter
from backend.layers.extraction import scan

DISCLAIMER = '自动归因存在误报和漏报。本系统仅为预审辅助工具，不能替代工程师人工终审。'
ROOT_CAUSES = {'source_document': '原始文档缺陷', 'retrieval': '检索链路缺陷',
               'hallucination': '抽取幻觉', 'insufficient_evidence': '证据不足'}


def anomaly(field, cause, code, message, evidence, **extra):
    return dict(field=field, root_cause=cause, root_cause_label=ROOT_CAUSES[cause], code=code,
                message=message, evidence=evidence, attribution='candidate', status='待人工复核', **extra)


def audit_field(field, spec, result, trace, all_chunks):
    found = scan(all_chunks, spec)
    good = [x for x in found if x['parsed']['value'] is not None and not x['parsed']['issue']]
    anomalies = []
    distinct = {json.dumps(x['parsed']['value'], sort_keys=True, ensure_ascii=False) for x in good}
    if len(distinct) > 1:
        anomalies.append(anomaly(field, 'source_document', 'contradiction', '同一产品同一版本出现不同规范值', [x['evidence'] for x in good]))
    for item in found:
        issue = item['parsed']['issue']
        if issue and issue != 'missing':
            anomalies.append(anomaly(field, 'source_document', issue, '单位、格式或产品族规则越界；需要工程事实确认', [item['evidence']]))
    hit_ids = {c['id'] for c in trace['hits']}
    missed = [x['evidence'] for x in good if x['evidence']['id'] not in hit_ids]
    if missed:
        in_candidates = any(c['id'] in trace['candidates'] for c in missed)
        code = 'rank_or_threshold_loss' if in_candidates else 'recall_miss'
        anomalies.append(anomaly(field, 'retrieval', code, '独立扫描发现可解析原文未进入最终证据；无法仅凭此区分排序和阈值错误', missed,
                                 retrieved_ids=sorted(hit_ids)))
    if result.get('rejection') == 'unsupported_proposal':
        anomalies.append(anomaly(field, 'hallucination', 'unsupported_proposal', '抽取候选值未被其引用的召回证据支持，已拒绝写入参数', trace['hits'], proposal=result['proposal']))
    elif result.get('rejection') == 'model_unavailable':
        anomalies.append(anomaly(field, 'insufficient_evidence', 'model_unavailable', '模型调用失败，不能形成可信抽取结果；不是源文档缺失的证明', trace['hits']))
    elif result.get('rejection') == 'model_abstained' and good:
        anomalies.append(anomaly(field, 'insufficient_evidence', 'model_abstained', '模型未给出结果，保留原文待人工判读', [x['evidence'] for x in good]))
    if not found or all(x['parsed']['issue'] == 'missing' for x in found):
        anomalies.append(anomaly(field, 'insufficient_evidence', 'missing_parameter', '当前可解析文档未提供该参数；也可能是解析器覆盖不足', [x['evidence'] for x in found]))
    if anomalies:
        result['status'] = 'review'
        # 同版矛盾/越界不能继续向下游传播一个任意选中的值。
        if any(a['root_cause'] in ('source_document', 'hallucination') for a in anomalies):
            result['value'] = None
    return anomalies


def summarize(runs, comparisons=()):
    anomalies = [a for r in runs for a in r['anomalies']] + [a for c in comparisons for a in c['anomalies']]
    return dict(documents=len({d for r in runs for d in r['document_ids']}),
                extracted_fields=sum(f['value'] is not None and f['status'] == 'supported' for r in runs for f in r['fields'].values()),
                schema_slots=sum(len(r['fields']) for r in runs),
                review_fields=sum(f['status'] == 'review' for r in runs for f in r['fields'].values()),
                changes=sum(i['operation'] != 'unchanged' for c in comparisons for i in c['items']),
                conflict_alerts=sum(a['root_cause'] == 'source_document' for a in anomalies),
                anomaly_count=len(anomalies), root_causes=dict(Counter(a['root_cause_label'] for a in anomalies)),
                disclaimer=DISCLAIMER)
