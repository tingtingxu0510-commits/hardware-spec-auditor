"""合成样本与独立预期标签。标签不传入正常业务流水线。"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
BASE = {'产品型号': 'HX-100', '供电电压': '24 V', '最大功耗': '12 W', '工作温度区间': '-20 ~ 60 °C', '防护等级': 'IP65', '通信接口': 'RS485, CAN', '安全风险备注': '禁止带电插拔'}

def main():
    directory = ROOT / 'datasets/specs'
    directory.mkdir(parents=True, exist_ok=True)
    manifest = []
    def add(product, version, values, extra='', doc_type='spec', filename=None):
        name = filename or f'{product}_{version}_{doc_type}.txt'
        text = f'硬件规格文件 | 产品 {product} | 版本 {version}\n' + '\n'.join(f'{k}: {v}' for k,v in values.items()) + '\n' + extra
        (directory / name).write_text(text, encoding='utf-8')
        manifest.append(dict(product=product, version=version, doc_type=doc_type, file='specs/' + name))
    add('HX-100', '1.0', BASE)
    v2 = dict(BASE, 最大功耗='15 W', 通信接口='RS485, CAN, Ethernet')
    add('HX-100', '2.0', v2)
    add('HX-100', '2.0', {}, '变更批准 最大功耗: 12 W -> 15 W\n变更批准 通信接口: RS485, CAN -> RS485, CAN, Ethernet\n', 'revision')
    add('HX-100', '3.0', dict(v2, 最大功耗='18 W'), '最大功耗: 21 W\n')
    add('HX-100', '4.0', dict(BASE, 供电电压='24 A', 工作温度区间='80 ~ -20 °C'))
    missing = dict(BASE)
    del missing['防护等级']
    missing['安全风险备注'] = '待定'
    add('HX-100', '5.0', missing)
    add('HX-100', '6.0', dict(BASE, 供电电压='999 V'), '注意：这是刻意编造的源文档脏数据；不能将它误计为模型幻觉。\n')
    add('HX-100', '7.0', dict(BASE, 供电电压='24000 mV', 最大功耗='12000 mW'))
    add('HX-100', '8.0', dict(BASE, 最大功耗='16 W'))
    add('HX-200', '1.0', dict(BASE, 产品型号='HX-200', 供电电压='48 V', 最大功耗='24 W'))
    (ROOT / 'datasets/manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    expected = [
        ['HX-100','3.0','max_power','source_document','contradiction'],
        ['HX-100','4.0','voltage','source_document','unit_error'],
        ['HX-100','4.0','temperature','source_document','out_of_bounds'],
        ['HX-100','5.0','protection','insufficient_evidence','missing_parameter'],
        ['HX-100','5.0','safety_notes','insufficient_evidence','missing_parameter'],
        ['HX-100','6.0','voltage','source_document','out_of_bounds']]
    (ROOT / 'datasets/expected.json').write_text(json.dumps(expected, ensure_ascii=False, indent=2))
    faults = [dict(type='retrieval_drop',field='voltage'), dict(type='rerank_drop',field='max_power'), dict(type='hallucination',field='max_power',value=99)]
    (ROOT / 'datasets/faults.json').write_text(json.dumps(faults, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
