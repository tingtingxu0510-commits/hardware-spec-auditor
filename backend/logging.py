import json
import logging
import time

logger = logging.getLogger('spec_audit')
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(handler)

def event(stage, **fields):
    logger.info(json.dumps(dict(time=time.time(), stage=stage, **fields), ensure_ascii=False))
