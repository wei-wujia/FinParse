"""Compatibility alias; implementation is pipeline.stage_quality."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.stage_quality')
