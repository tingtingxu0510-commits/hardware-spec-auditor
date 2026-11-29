from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
import os
import uuid
from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pypdf.errors import PdfReadError
from zipfile import BadZipFile
from backend.config import load_config
from backend.pipeline import Platform
from backend.logging import event


class Pair(BaseModel):
    product: str = Field(min_length=1, max_length=100)
    old_version: str = Field(min_length=1, max_length=100)
    new_version: str = Field(min_length=1, max_length=100)

class Version(BaseModel):
    product: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=100)

class Batch(BaseModel):
    versions: list[Version] = Field(min_length=1, max_length=100)
    comparisons: list[Pair] = Field(default_factory=list, max_length=100)

class DocumentState(BaseModel):
    active: bool


def create_app(config=None):
    platform = Platform(config or load_config(os.getenv('SPEC_CONFIG')))
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='quality-batch')

    @asynccontextmanager
    async def lifespan(app):
        for job in platform.store.all('jobs'):
            if job['status'] in ('queued', 'running'):
                job.update(status='interrupted', error='服务重启，任务已中断；请重新提交')
                platform.store.job(job)
        yield
        executor.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(title='硬件规格预审平台', version='1.0.0', lifespan=lifespan)
    app.state.platform = platform

    @app.exception_handler(ValueError)
    async def bad_value(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=422, content={'detail': str(exc)})

    @app.exception_handler(KeyError)
    async def not_found(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=404, content={'detail': str(exc)})

    @app.get('/health')
    def health():
        return {'status': 'ok', 'retrieval_mode': platform.config['retrieval']['mode'], 'extraction_mode': platform.config['extraction']['mode']}

    @app.post('/documents')
    def upload(product: str = Form(...), version: str = Form(...), doc_type: str = Form('spec'), file: UploadFile = File(...)):
        content = file.file.read(platform.config['batch']['max_upload_bytes']+1)
        try:
            row = platform.upload(product, version, doc_type, file.filename or 'upload.txt', content)
        except (UnicodeError, OSError, PdfReadError, BadZipFile) as exc:
            raise HTTPException(422, '文档无法解析，请检查格式和编码') from exc
        return {k: row[k] for k in ('id','product','version','type','name','active')}

    @app.get('/documents')
    def documents():
        return [{k:v for k,v in d.items() if k not in ('text','chunks')} for d in platform.store.documents()]

    @app.patch('/documents/{doc_id}')
    def state(doc_id: str, body: DocumentState):
        platform.set_active(doc_id, body.active)
        return {'id': doc_id, 'active': body.active}

    @app.get('/parameters/{product}/{version}')
    def parameters(product: str, version: str):
        return platform.latest(product, version)

    def execute(job, body):
        job['status'] = 'running'
        platform.store.job(job)
        # 整批持锁，保证任务内的文档集合稳定；代价是上传和作废等待。
        with platform.lock:
            for v in body.versions:
                try:
                    report = platform.run(v.product, v.version)
                    job['run_ids'].append(report['id'])
                    job['processed'] += 1
                except Exception as exc:
                    job['errors'].append(dict(product=v.product, version=v.version, error=str(exc)))
                platform.store.job(job)
            for pair in body.comparisons:
                try:
                    report = platform.comparison(pair.product, pair.old_version, pair.new_version)
                    job['comparison_ids'].append(report['id'])
                except Exception as exc:
                    job['errors'].append(dict(comparison=pair.model_dump(), error=str(exc)))
            job['status'] = 'partial_failed' if job['errors'] and job['run_ids'] else 'failed' if job['errors'] else 'completed'
            platform.store.job(job)
            event('batch_complete', job_id=job['id'], status=job['status'])

    @app.post('/jobs', status_code=202)
    def submit(body: Batch):
        unique = {(v.product, v.version) for v in body.versions}
        if len(unique) != len(body.versions):
            raise ValueError('批次包含重复版本')
        if sum(len(platform.store.documents(p,v,active_only=True)) for p,v in unique) > platform.config['batch']['max_documents']:
            raise ValueError('批次文档数超出限制')
        if sum(j['status'] in ('queued','running') for j in platform.store.all('jobs')) >= 10:
            raise HTTPException(429, '后台队列已满，请稍后提交')
        job = dict(id=uuid.uuid4().hex, status='queued', processed=0, total=len(body.versions), run_ids=[], comparison_ids=[], errors=[])
        platform.store.job(job)
        executor.submit(execute, job.copy(), body)
        return job

    @app.get('/jobs')
    def jobs():
        return platform.store.all('jobs')

    @app.get('/jobs/{job_id}')
    def job_status(job_id: str):
        for job in platform.store.all('jobs'):
            if job['id'] == job_id:
                return job
        raise KeyError(job_id)

    @app.get('/jobs/{job_id}/report')
    def job_report(job_id: str):
        job = job_status(job_id)
        runs = [r for r in platform.store.all('runs') if r['id'] in job['run_ids']]
        comparisons = [c for c in platform.store.all('comparisons') if c['id'] in job['comparison_ids']]
        from backend.layers.audit import summarize
        return dict(job=job, summary=summarize(runs, comparisons), runs=runs, comparisons=comparisons)

    @app.post('/comparisons')
    def comparison(body: Pair):
        return platform.comparison(body.product, body.old_version, body.new_version)

    @app.get('/dashboard')
    def dashboard():
        with platform.lock:
            return platform.dashboard()

    @app.get('/bad-cases/export')
    def export():
        with platform.lock:
            result = platform.dashboard()
        return Response(json.dumps(result, ensure_ascii=False, indent=2), media_type='application/json',
                        headers={'Content-Disposition': 'attachment; filename="bad-cases.json"'})

    return app

app = create_app()
