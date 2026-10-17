"""Compatibility alias; implementation is pipeline.model_pool."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.model_pool')
