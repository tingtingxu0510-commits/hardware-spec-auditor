import hashlib
import io
import json
import re
import time
import uuid
from pathlib import Path
from backend.logging import event

class DocumentManager:
    def __init__(self, store, config):
        self.store, self.config = store, config

    def upload(self, product, version, doc_type, name, content):
        started = time.perf_counter()
        if not all(isinstance(x, str) and x.strip() and len(x) <= 100 for x in (product, version, doc_type)):
            raise ValueError('产品、版本、类型不能为空且不超过100字符')
        if len(content) > self.config['batch']['max_upload_bytes']:
            raise ValueError('文件超过大小限制')
        suffix = Path(name).suffix.lower()
        if suffix in ('.txt', '.md'):
            pages = [content.decode('utf-8-sig')]
        elif suffix == '.pdf':
            from pypdf import PdfReader
            pages = [p.extract_text() or '' for p in PdfReader(io.BytesIO(content)).pages]
        elif suffix == '.docx':
            from docx import Document
            doc = Document(io.BytesIO(content))
            pages = ['\n'.join([p.text for p in doc.paragraphs] + [' | '.join(c.text for c in row.cells) for t in doc.tables for row in t.rows])]
        else:
            raise ValueError('只支持 UTF-8 TXT/MD、文本PDF、DOCX')
        if not ''.join(pages).strip():
            raise ValueError('没有可提取文本，扫描PDF需先OCR')
        if len(pages) > self.config['batch'].get('max_pages', 500):
            raise ValueError('文档页数超过限制')
        digest = hashlib.sha256(content).hexdigest()
        for old in self.store.documents(product, version):
            if old['digest'] == digest and old['type'] == doc_type:
                if not old['active']:
                    raise ValueError('重复文件已作废；请明确恢复后重新处理')
                return old
        doc_id, chunks = uuid.uuid4().hex, []
        for page, text in enumerate(pages, 1):
            for line, raw in enumerate(text.splitlines(), 1):
                clean = re.sub(r'[ \t\u00a0]+', ' ', raw).strip()
                if clean:
                    chunks.append(dict(id=f'{doc_id}:{page}:{line}', doc_id=doc_id, page=page,
                                       line=line, raw=raw, text=clean, product=product, version=version))
        if len(chunks) > self.config['batch'].get('max_chunks_per_document', 5000):
            raise ValueError('文档片段数超过限制')
        raw_dir = self.store.root / 'originals'
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / (doc_id + suffix)).write_bytes(content)
        row = dict(id=doc_id, product=product, version=version, type=doc_type,
                   name=Path(name).name, digest=digest, active=1, text='\n'.join(pages), chunks=chunks)
        with self.store.connect() as db:
            db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)',
                       tuple(row[k] for k in ('id','product','version','type','name','digest','active','text')) + (json.dumps(chunks, ensure_ascii=False),))
        event('document_processed', doc_id=doc_id, product=product, version=version,
              duration_ms=round((time.perf_counter()-started)*1000, 3), chunks=len(chunks))
        return row

    def set_active(self, doc_id, active):
        with self.store.connect() as db:
            cursor = db.execute('UPDATE documents SET active=? WHERE id=?', (int(active), doc_id))
            if cursor.rowcount == 0:
                raise KeyError(doc_id)
        event('document_status', doc_id=doc_id, active=active)
