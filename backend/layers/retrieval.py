import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
import faiss
import numpy as np
from rank_bm25 import BM25Okapi
from backend.config import ROOT
from backend.logging import event


def tokens(text):
    # 单字+双字兼顾中文无分词词典场景；牺牲专业词语语义。
    text = text.lower()
    words = re.findall(r'[a-z0-9_.-]+|[\u4e00-\u9fff]', text)
    chinese = ''.join(re.findall(r'[\u4e00-\u9fff]', text))
    return words + [chinese[i:i+2] for i in range(len(chinese)-1)] or ['<empty>']


def hash_vectors(texts, dimension):
    values = np.zeros((len(texts), dimension), dtype='float32')
    for i, text in enumerate(texts):
        for token in tokens(text):
            digest = hashlib.sha256(token.encode()).digest()
            values[i, int.from_bytes(digest[:4], 'little') % dimension] += 1 if digest[4] % 2 else -1
    faiss.normalize_L2(values)
    return values


def candidate_ids(bm25, index, vector, query, cfg, total):
    count = min(cfg['candidate_k'], total)
    bm_order = np.argsort(-bm25.get_scores(tokens(query)), kind='stable')[:count].tolist()
    _, vec_order = index.search(vector, count)
    fused = {}
    for order in (bm_order, vec_order[0].tolist()):
        for rank, idx in enumerate(order, 1):
            fused[idx] = fused.get(idx, 0) + 1 / (cfg['rrf_k'] + rank)
    return sorted(fused, key=lambda i: (-fused[i], i))[:count], fused


class HybridRetriever:
    def __init__(self, chunks, config, index_path, trace_id):
        started = time.perf_counter()
        self.chunks, self.cfg, self.trace_id = chunks, config['retrieval'], trace_id
        self.schema = config['schema']
        self.fields = list(self.schema)
        self.queries = [' '.join(self.schema[f]['aliases']) for f in self.fields]
        self.warnings, self.cross_scores = [], None
        texts = [c['text'] for c in chunks]
        self.mode = self.cfg['mode']
        if self.mode == 'neural':
            for attempt in range(self.cfg['retries'] + 1):
                try:
                    result = subprocess.run([sys.executable, '-m', 'backend.model_worker'],
                        input=json.dumps(dict(config=self.cfg, texts=texts, queries=self.queries)),
                        capture_output=True, text=True, cwd=ROOT, timeout=self.cfg['timeout_seconds'], check=True)
                    payload = json.loads(result.stdout.strip().splitlines()[-1])
                    vectors = np.asarray(payload['embeddings'], dtype='float32')
                    self.cross_scores = payload['scores']
                    break
                except (subprocess.SubprocessError, ValueError, KeyError) as exc:
                    event('model_retry', trace_id=trace_id, attempt=attempt, error=type(exc).__name__)
            else:
                self.mode = 'offline_degraded'
                self.warnings.append('神经检索/重排失败，已降级为哈希向量与词面重排；结果必须人工复核')
        if self.mode != 'neural':
            vectors = hash_vectors(texts + self.queries, self.cfg['dimension'])
        self.doc_vectors, self.query_vectors = vectors[:len(texts)], vectors[len(texts):]
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(self.doc_vectors)
        index_path = Path(index_path)
        index_path.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(index_path / 'vectors.faiss'))
        (index_path / 'evidence.json').write_text(json.dumps(dict(mode=self.mode, chunks=chunks), ensure_ascii=False, indent=2))
        self.bm25 = BM25Okapi([tokens(t) for t in texts])
        self.build_ms = (time.perf_counter() - started) * 1000

    def search(self, field):
        started = time.perf_counter()
        position = self.fields.index(field)
        candidates, fused = candidate_ids(self.bm25, self.index, self.query_vectors[position:position+1], self.queries[position], self.cfg, len(self.chunks))
        aliases = self.schema[field]['aliases']
        ranked = []
        for idx in candidates:
            text = self.chunks[idx]['text']
            lexical = max(float(alias in text) for alias in aliases)
            cosine = max(0, float(self.doc_vectors[idx] @ self.query_vectors[position]))
            confidence = 0.75 * lexical + 0.25 * cosine
            if self.cfg['rerank'] and self.cross_scores is not None:
                confidence = float(self.cross_scores[position][idx])
            ranked.append(dict(**self.chunks[idx], score=round(confidence, 6), rrf_score=fused[idx]))
        if self.cfg['rerank']:
            ranked.sort(key=lambda c: (-c['score'], -c['rrf_score'], c['id']))
        hits = [c for c in ranked[:self.cfg['top_k']] if c['score'] >= self.cfg['confidence_threshold']]
        ms = (time.perf_counter() - started) * 1000
        event('retrieval', trace_id=self.trace_id, field=field, mode=self.mode,
              candidate_count=len(candidates), hit_count=len(hits), duration_ms=round(ms, 3))
        return dict(trace_id=self.trace_id, hits=hits, candidates=[c['id'] for c in ranked], duration_ms=ms,
                    rerank=self.cfg['rerank'], mode=self.mode)
