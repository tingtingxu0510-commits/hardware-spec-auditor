"""将样本送入正在运行的HTTP服务，并提交包含比对的后台批次。"""
import json
import os
from pathlib import Path
import httpx

root = Path(__file__).resolve().parents[1]
base = os.getenv('SPEC_API_URL', 'http://127.0.0.1:8000')
manifest = json.loads((root/'datasets/manifest.json').read_text())
with httpx.Client(base_url=base, timeout=120) as client:
    for item in manifest:
        path = root/'datasets'/item['file']
        response = client.post('/documents', data={k:item[k] for k in ('product','version','doc_type')}, files={'file':(path.name,path.read_bytes())})
        response.raise_for_status()
    versions = list(dict.fromkeys((d['product'],d['version']) for d in manifest))
    response = client.post('/jobs',json={'versions':[dict(product=p,version=v) for p,v in versions],
        'comparisons':[dict(product='HX-100',old_version=a,new_version=b) for a,b in [('1.0','2.0'),('2.0','3.0'),('1.0','5.0'),('1.0','7.0'),('1.0','8.0')]]})
    response.raise_for_status()
    print(response.json())
