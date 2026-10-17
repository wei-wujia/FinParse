"""Compatibility alias; implementation is pipeline.status_history."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.status_history')
