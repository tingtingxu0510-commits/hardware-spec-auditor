import json
import pytest
from backend.config import ROOT, load_config
from backend.pipeline import Platform

@pytest.fixture
def cfg(tmp_path):
    value = load_config()
    value['storage'] = str(tmp_path)
    return value

@pytest.fixture
def platform(cfg):
    app = Platform(cfg)
    for d in json.loads((ROOT/'datasets/manifest.json').read_text()):
        path = ROOT/'datasets'/d['file']
        app.upload(d['product'],d['version'],d['doc_type'],path.name,path.read_bytes())
    return app
