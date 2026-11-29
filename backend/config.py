from pathlib import Path
import hashlib
import json
import yaml

ROOT = Path(__file__).resolve().parents[1]

def load_config(path=None):
    cfg = yaml.safe_load(Path(path or ROOT / 'config/settings.yaml').read_text())
    r = cfg['retrieval']
    if not 1 <= r['top_k'] <= r['candidate_k'] or not 0 <= r['confidence_threshold'] <= 1:
        raise ValueError('检索配置越界')
    if r['mode'] not in ('offline', 'neural'):
        raise ValueError('未知检索模式')
    if cfg['extraction']['mode'] not in ('rules', 'openai_compatible'):
        raise ValueError('未知抽取模式')
    return cfg

def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
