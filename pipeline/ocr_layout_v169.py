"""Compatibility alias; implementation is pipeline.ocr_layout."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.ocr_layout')
