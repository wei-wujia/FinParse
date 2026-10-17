"""Compatibility alias; implementation is pipeline.model_source_context."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.model_source_context')
