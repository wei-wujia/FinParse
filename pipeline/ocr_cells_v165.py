"""Compatibility alias; implementation is pipeline.ocr_cells."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.ocr_cells')
