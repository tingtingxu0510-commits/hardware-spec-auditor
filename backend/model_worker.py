"""隔离模型加载/推理，父进程可在硬超时后杀死本进程，避免线程超时后仍占资源。"""
import json
import sys
import os
from pathlib import Path
os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[1] / "runtime/models"))

def main():
    request = json.loads(sys.stdin.read())
    from sentence_transformers import SentenceTransformer, CrossEncoder
    import torch
    cfg = request['config']
    torch.set_num_threads(2)
    model = SentenceTransformer(cfg['embedding_model'], revision=cfg.get('embedding_revision'), device='cpu', local_files_only=cfg['local_files_only'])
    texts, queries = request['texts'], request['queries']
    embeddings = model.encode(texts + queries, normalize_embeddings=True, show_progress_bar=False).tolist()
    scores = None
    if cfg['rerank']:
        ranker = CrossEncoder(cfg['cross_encoder_model'], revision=cfg.get('cross_encoder_revision'), device='cpu', local_files_only=cfg['local_files_only'])
        from backend.layers.retrieval import tokens, candidate_ids
        from rank_bm25 import BM25Okapi
        import faiss
        import numpy as np
        vecs = np.asarray(embeddings, dtype='float32')
        index = faiss.IndexFlatIP(vecs.shape[1])
        index.add(vecs[:len(texts)])
        bm = BM25Okapi([tokens(t) for t in texts])
        pairs, mapping = [], []
        for q, query in enumerate(queries):
            candidates, _ = candidate_ids(bm, index, vecs[len(texts)+q:len(texts)+q+1], query, cfg, len(texts))
            for idx in candidates:
                pairs.append([query, texts[idx]])
                mapping.append((q, idx))
        scores = np.zeros((len(queries), len(texts)), dtype='float32')
        predictions = ranker.predict(pairs, activation_fn=torch.nn.Sigmoid(), show_progress_bar=False)
        for (q, idx), value in zip(mapping, predictions):
            scores[q, idx] = float(value)
        scores = scores.tolist()
    print(json.dumps(dict(embeddings=embeddings, scores=scores)))

if __name__ == '__main__':
    main()
