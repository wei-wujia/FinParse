"""Compatibility alias; implementation is pipeline.live_extraction."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module("pipeline.live_extraction")
