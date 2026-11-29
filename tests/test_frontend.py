from streamlit.testing.v1 import AppTest
import httpx
from backend.config import ROOT


def test_workbench_empty_state(monkeypatch):
    payloads = {'/health':dict(status='ok',retrieval_mode='offline',extraction_mode='rules'),'/documents':[], '/jobs':[],
                '/dashboard':dict(documents_total=0,extracted_fields=0,changes=0,conflict_alerts=0,documents_active=0,
                    stale_versions=0,review_fields=0,root_causes={},bad_cases=[],disclaimer='预审辅助，人工终审')}
    def fake(method,url,**kwargs):
        path=httpx.URL(url).path
        return httpx.Response(200,json=payloads[path],request=httpx.Request(method,url))
    monkeypatch.setattr(httpx,'request',fake)
    app=AppTest.from_file(str(ROOT/'frontend/app.py')).run(timeout=20)
    assert not app.exception
    assert len(app.tabs)==6
    assert app.title[0].value=='产品规格单智能校验平台'
