import time
from fastapi.testclient import TestClient
from backend.api import create_app
from backend.config import ROOT


def test_api_batch_and_export(cfg):
    app=create_app(cfg)
    with TestClient(app) as client:
        assert client.get('/health').status_code==200
        path=ROOT/'datasets/specs/HX-100_1.0_spec.txt'
        response=client.post('/documents',data={'product':'HX-100','version':'1.0','doc_type':'spec'},files={'file':(path.name,path.read_bytes())})
        assert response.status_code==200
        doc_id=response.json()['id']
        job=client.post('/jobs',json={'versions':[{'product':'HX-100','version':'1.0'}]}).json()
        for _ in range(200):
            status=client.get('/jobs/'+job['id']).json()
            if status['status'] not in ('queued','running'): break
            time.sleep(0.01)
        assert status['status']=='completed'
        report=client.get('/jobs/'+job['id']+'/report').json()
        assert report['summary']['extracted_fields']==7
        assert client.get('/parameters/HX-100/1.0').json()['stale'] is False
        assert client.get('/bad-cases/export').status_code==200
        assert client.patch('/documents/'+doc_id,json={'active':False}).status_code==200
        assert client.get('/parameters/HX-100/1.0').json()['stale'] is True
        assert client.get('/jobs/unknown').status_code==404
        assert client.post('/jobs',json={'versions':[]}).status_code==422


def test_partial_batch_and_restart(cfg):
    app=create_app(cfg)
    app.state.platform.store.job(dict(id='old',status='running'))
    with TestClient(app) as client:
        assert client.get('/jobs/old').json()['status']=='interrupted'
        path=ROOT/'datasets/specs/HX-100_1.0_spec.txt'
        client.post('/documents',data={'product':'HX-100','version':'1.0'},files={'file':(path.name,path.read_bytes())})
        response=client.post('/jobs',json={'versions':[dict(product='HX-100',version='1.0'),dict(product='missing',version='1')]})
        assert response.status_code==202
        for _ in range(200):
            job=client.get('/jobs/'+response.json()['id']).json()
            if job['status'] not in ('queued','running'): break
            time.sleep(0.01)
        assert job['status']=='partial_failed' and len(job['errors'])==1


def test_size_limit(cfg):
    cfg['batch']['max_upload_bytes']=2
    with TestClient(create_app(cfg)) as client:
        assert client.post('/documents',data={'product':'p','version':'v'},files={'file':('a.txt',b'abc')}).status_code==422


def test_corrupt_pdf_returns_validation_error(cfg):
    with TestClient(create_app(cfg)) as client:
        result=client.post('/documents',data={'product':'p','version':'v'},files={'file':('a.pdf',b'broken')})
        assert result.status_code==422
