import io
import json
import subprocess
import pytest
import httpx
from backend.config import ROOT, load_config
from backend.layers.extraction import parse_value, Extractor
from backend.layers.retrieval import HybridRetriever
from backend.pipeline import Platform
from scripts.run_experiment import evaluate

@pytest.mark.parametrize('field,text,value,issue', [
 ('voltage','供电电压: 24000 mV',24,None),('max_power','最大功耗: 0.012 kW',12,None),
 ('voltage','供电电压: 24 A',None,'unit_error'),('voltage','供电电压: 24',None,'unit_error'),
 ('voltage','供电电压: 999 V',999,'out_of_bounds'),('temperature','工作温度: -40 ~ 85 °C',[-40,85],None),
 ('temperature','工作温度: 80 ~ -20 °C',[80,-20],'out_of_bounds'),
 ('temperature','工作温度: -41 ~ 85 °C',[-41,85],'out_of_bounds'),
 ('protection','防护等级: IP99','IP99','invalid_format'),('interfaces','通信接口: CAN, RS485, CAN',['CAN','RS485'],None),
 ('safety_notes','安全风险备注: 待定',None,'missing')])
def test_units(field,text,value,issue):
    r = parse_value(text,load_config()['schema'][field])
    assert r['value'] == value and r['issue'] == issue


def test_clean_evidence_and_isolation(platform):
    run = platform.run('HX-100','1.0')
    assert not run['anomalies']
    assert len(run['fields']) == 7
    for field in run['fields'].values():
        assert field['status'] == 'supported' and field['evidence']
        assert all(c['product']=='HX-100' and c['version']=='1.0' and c['raw'] for c in field['evidence'])
    assert platform.run('HX-200','1.0')['fields']['voltage']['value'] == 48


def test_all_ground_truth(platform):
    versions = sorted({(d['product'],d['version']) for d in platform.store.documents()})
    runs = [platform.run(p,v) for p,v in versions]
    result = evaluate(runs,json.loads((ROOT/'datasets/expected.json').read_text()))
    assert result['tp'] == 6 and result['fp'] == result['fn'] == 0

@pytest.mark.parametrize('version,field,code', [('3.0','max_power','contradiction'),('4.0','voltage','unit_error'),('5.0','protection','missing_parameter'),('6.0','voltage','out_of_bounds')])
def test_invalid_values_not_published(platform,version,field,code):
    run = platform.run('HX-100',version)
    assert run['fields'][field]['value'] is None
    assert run['fields'][field]['status'] == 'review'
    assert any(a['field']==field and a['code']==code for a in run['anomalies'])

@pytest.mark.parametrize('fault,code,cause', [
 ({'type':'retrieval_drop','field':'voltage'},'recall_miss','retrieval'),
 ({'type':'rerank_drop','field':'voltage'},'rank_or_threshold_loss','retrieval'),
 ({'type':'hallucination','field':'voltage','value':99},'unsupported_proposal','hallucination')])
def test_fault_attribution(platform,fault,code,cause):
    run = platform.run('HX-100','1.0',fault)
    assert any(a['code']==code and a['root_cause']==cause for a in run['anomalies'])
    assert run['fields']['voltage']['value'] is None


def test_version_changes_and_units(platform):
    for v in ['1.0','2.0','3.0','5.0','7.0','8.0']:
        platform.run('HX-100',v)
    normal = platform.comparison('HX-100','1.0','2.0')
    assert sum(i['classification']=='合理版本迭代变更' for i in normal['items']) == 2
    assert not normal['anomalies']
    normalized = platform.comparison('HX-100','1.0','7.0')
    assert all(i['classification']=='无变更' for i in normalized['items'])
    conflict = platform.comparison('HX-100','2.0','3.0')
    assert next(i for i in conflict['items'] if i['field']=='max_power')['classification']=='参数冲突异常'
    unapproved = platform.comparison('HX-100','1.0','8.0')
    assert unapproved['anomalies'][0]['code']=='unapproved_change'
    missing = platform.comparison('HX-100','1.0','5.0')
    assert next(i for i in missing['items'] if i['field']=='protection')['presence']=='unverified'
    added = platform.comparison('HX-100','5.0','1.0')
    assert next(i for i in added['items'] if i['field']=='protection')['operation']=='added'


def test_idempotent_upload_and_invalidation(platform):
    doc = platform.store.documents('HX-100','1.0')[0]
    original_count = len(platform.store.documents())
    same = platform.upload('HX-100','1.0','spec',doc['name'],(ROOT/'datasets/specs'/doc['name']).read_bytes())
    assert same['id']==doc['id'] and len(platform.store.documents())==original_count
    platform.run('HX-100','1.0')
    platform.run('HX-100','2.0')
    platform.set_active(doc['id'],False)
    assert platform.latest('HX-100','1.0')['stale']
    with pytest.raises(ValueError): platform.comparison('HX-100','1.0','2.0')
    assert platform.dashboard()['stale_versions']==1
    with pytest.raises(ValueError): platform.run('HX-100','1.0')


def test_new_document_and_config_invalidate(platform):
    platform.run('HX-100','1.0')
    platform.upload('HX-100','1.0','test','test.txt','测试备注: 新材料'.encode())
    assert platform.latest('HX-100','1.0')['stale']
    platform.run('HX-100','1.0')
    platform.config['retrieval']['top_k']=5
    assert platform.latest('HX-100','1.0')['stale']


def test_metrics_not_double_counted(platform):
    for _ in range(2):
        platform.run('HX-100','1.0')
        platform.run('HX-100','2.0')
        platform.comparison('HX-100','1.0','2.0')
        platform.comparison('HX-100','1.0','2.0')
    stats = platform.dashboard()
    assert stats['extracted_fields']==14 and stats['changes']==2


def test_neural_failure_degrades(platform,monkeypatch):
    platform.config['retrieval']['mode']='neural'
    calls = []
    def timeout(*args,**kwargs):
        calls.append(1)
        raise subprocess.TimeoutExpired('worker',0.01)
    monkeypatch.setattr(subprocess,'run',timeout)
    report = platform.run('HX-100','1.0')
    assert len(calls)==2 and report['retrieval_mode']=='offline_degraded'
    assert all(f['status']=='review' for f in report['fields'].values())
    assert report['warnings']


def test_model_failure_never_fabricates(platform,monkeypatch):
    platform.config['extraction']['mode']='openai_compatible'
    def timeout(*args,**kwargs): raise httpx.ReadTimeout('timeout')
    monkeypatch.setattr(httpx,'post',timeout)
    report = platform.run('HX-100','1.0')
    assert all(f['value'] is None for f in report['fields'].values())
    assert len([a for a in report['anomalies'] if a['code']=='model_unavailable'])==7


def test_forged_citation_rejected(cfg):
    extractor = Extractor(cfg)
    trace = {'hits':[dict(id='known',text='供电电压: 24 V')]}
    result = extractor.extract('voltage',trace,dict(value=24,unit='V',evidence_ids=['unknown']))
    assert result['value'] is None and result['rejection']=='unsupported_proposal'


def test_empty_and_unsupported_docs(cfg):
    app = Platform(cfg)
    for name,content in [('empty.txt',b' '),('evil.exe',b'content')]:
        with pytest.raises(ValueError): app.upload('p','v','spec',name,content)
    with pytest.raises(KeyError): app.set_active('does-not-exist',False)


def test_docx_table_and_pdf(cfg):
    from docx import Document
    from pypdf import PdfWriter
    document=Document()
    document.add_paragraph('产品型号: HX-100')
    table=document.add_table(rows=1,cols=1)
    table.cell(0,0).text='供电电压: 24 V'
    content=io.BytesIO()
    document.save(content)
    app=Platform(cfg)
    row=app.upload('HX-100','1.0','spec','spec.docx',content.getvalue())
    assert any('24 V' in c['raw'] for c in row['chunks'])
    pdf=PdfWriter()
    pdf.add_blank_page(width=100,height=100)
    content=io.BytesIO()
    pdf.write(content)
    with pytest.raises(ValueError,match='OCR'): app.upload('p','v','spec','scan.pdf',content.getvalue())


def test_high_threshold_abstains(platform):
    platform.config['retrieval']['confidence_threshold']=1.0
    report=platform.run('HX-100','1.0')
    assert all(f['value'] is None for f in report['fields'].values())
    assert all(a['root_cause']=='retrieval' for a in report['anomalies'])


def test_without_reranking(platform):
    platform.config['retrieval']['rerank']=False
    report=platform.run('HX-100','1.0')
    assert report['fields']['voltage']['value']==24
    assert all(not t['rerank'] for t in report['traces'].values())


def test_supported_model_response(cfg):
    extractor=Extractor(cfg)
    evidence=dict(id='known',text='供电电压: 24 V')
    result=extractor.extract('voltage',dict(hits=[evidence]),dict(value=24,unit='V',evidence_ids=['known']))
    assert result['status']=='supported' and result['value']==24


def test_model_wrong_unit_rejected(cfg):
    extractor=Extractor(cfg)
    result=extractor.extract('voltage',dict(hits=[dict(id='known',text='供电电压: 24 V')]),dict(value=24,unit='A',evidence_ids=['known']))
    assert result['value'] is None and result['rejection']=='unsupported_proposal'


def test_malformed_model_response(cfg,monkeypatch):
    cfg['extraction']['mode']='openai_compatible'
    response=httpx.Response(200,json={'choices':[{'message':{'content':'not json'}}]},request=httpx.Request('POST','http://localhost'))
    monkeypatch.setattr(httpx,'post',lambda *a,**kw:response)
    result=Extractor(cfg).extract('voltage',dict(hits=[dict(id='a',text='供电电压: 24 V')]))
    assert result['value'] is None and result['rejection']=='model_unavailable'


def test_cross_document_conflict(platform):
    platform.upload('HX-100','1.0','test','test.txt','供电电压: 48 V'.encode())
    result=platform.run('HX-100','1.0')
    assert result['fields']['voltage']['value'] is None
    conflict=next(a for a in result['anomalies'] if a['code']=='contradiction')
    assert len({c['doc_id'] for c in conflict['evidence']})==2
