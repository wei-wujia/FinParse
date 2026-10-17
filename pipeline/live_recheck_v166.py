"""Compatibility alias; implementation is pipeline.receipt_recheck."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.receipt_recheck')
