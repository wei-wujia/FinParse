"""Compatibility alias; implementation is pipeline.input_sources."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.input_sources')
