"""Compatibility alias; implementation is pipeline.reliability."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.reliability')
