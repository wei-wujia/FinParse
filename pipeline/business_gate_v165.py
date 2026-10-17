"""Compatibility alias; implementation is pipeline.business_gate."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.business_gate')
