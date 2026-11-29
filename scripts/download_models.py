"""只下载模型权重，不上传任何规格资料。缓存位于项目runtime/models。"""
import os
from pathlib import Path
from backend.config import ROOT, load_config

os.environ.setdefault('HF_HOME', str(ROOT/'runtime/models'))
os.environ.setdefault('HF_HUB_DISABLE_XET','1')
os.environ.setdefault('HF_HUB_ETAG_TIMEOUT','15')
os.environ.setdefault('HF_HUB_DOWNLOAD_TIMEOUT','60')
from huggingface_hub import snapshot_download

if __name__ == '__main__':
    cfg=load_config()['retrieval']
    for name, revision in ((cfg['embedding_model'], cfg.get('embedding_revision')), (cfg['cross_encoder_model'], cfg.get('cross_encoder_revision'))):
        path=snapshot_download(name, revision=revision, allow_patterns=['*.json','*.safetensors','*.txt','*.model','*.bin'],
                               ignore_patterns=['onnx/*','openvino/*','*.onnx','*training*'], max_workers=2)
        print(name,path)
