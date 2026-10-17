"""Compatibility alias; implementation is pipeline.source_completion."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.source_completion')
