"""Public native-first parser with read-only legacy format compatibility."""
from .parser_regions import parse, close_engine
from .legacy_ocr_format import Cells, convert
