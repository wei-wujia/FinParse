"""Literal source operations; no inference, mutable cache or result input."""
import re

def norm(text):
    return re.sub(r'\s+', '', text or '').replace('（', '(').replace('）', ')')

def unique(refs):
    return list({b['block_id']: b for b in refs if b.get('text','').strip()}.values())

def blocks(doc):
    return {b['block_id']: b for p in doc['pages'] for b in p['blocks']}


def without_empty_text(doc):
    """Ignore blank OCR/text separators; empty table cells retain geometry."""
    return {**doc, 'pages': [{**p, 'blocks': [b for b in p['blocks']
            if b.get('block_type') == 'table_cell' or b.get('text', '').strip()]}
            for p in doc['pages']]}
