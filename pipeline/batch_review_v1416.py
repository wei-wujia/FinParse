"""Compatibility alias; implementation is pipeline.review_batch."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.review_batch')
