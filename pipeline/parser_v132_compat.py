"""Legacy imports remain readable; parsing uses the supported current CPU engine."""
from .legacy_ocr_format import Cells, convert

def parse(aid, use_ocr=True, progress=lambda message: None, **kwargs):
    from .parser_regions import parse as current_parse
    return current_parse(aid, use_ocr, progress, **kwargs)
