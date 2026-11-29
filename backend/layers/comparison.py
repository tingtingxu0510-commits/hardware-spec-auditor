from backend.layers.audit import anomaly, DISCLAIMER
from backend.layers.extraction import parse_value


def revision_evidence(chunks, spec, old, new):
    """明确的双值修订说明只是变更依据，不等价于PLM审批。"""
    evidence = []
    for c in chunks:
        text = c['text']
        if '变更批准' not in text or '->' not in text:
            continue
        for label in spec['aliases']:
            marker = label + ':'
            if marker in text:
                before, after = text.split(marker, 1)[1].split('->', 1)
                a, b = parse_value(marker + before.strip(), spec), parse_value(marker + after.strip(), spec)
                if a and b and a['value'] == old and b['value'] == new and not a['issue'] and not b['issue']:
                    evidence.append(c)
    return evidence


def compare(old, new, schema, chunks):
    items, anomalies = [], []
    for field, spec in schema.items():
        a, b = old['fields'][field], new['fields'][field]
        x, y = a['value'], b['value']
        operation = 'unchanged' if x == y else 'added' if x is None else 'deleted' if y is None else 'modified'
        evidence = a['evidence'] + b['evidence']
        approvals = revision_evidence(chunks, spec, x, y) if x != y else []
        if a['status'] != 'supported' or b['status'] != 'supported':
            classification = '参数冲突异常' if any(z['field'] == field and z['root_cause'] == 'source_document' for r in (old, new) for z in r['anomalies']) else '待人工复核'
            # 缺少可信值不是确定的删除；操作语义单独保留，presence说明证据可见性。
            presence = 'unverified'
        elif x == y:
            classification, presence = '无变更', 'verified'
        elif approvals:
            classification, presence = '合理版本迭代变更', 'verified'
        else:
            classification, presence = '待人工复核', 'verified'
            anomalies.append(anomaly(field, 'insufficient_evidence', 'unapproved_change',
                '两版参数不同，但未发现匹配旧值和新值的修订依据；不能直接断言冲突', evidence))
        items.append(dict(field=field, label=spec['label'], old=x, new=y, unit=spec.get('unit'),
                          operation=operation, classification=classification, presence=presence,
                          evidence=evidence, change_evidence=approvals))
    return dict(product=old['product'], old_version=old['version'], new_version=new['version'],
                run_ids=[old['id'], new['id']], items=items, anomalies=anomalies, disclaimer=DISCLAIMER)
