"""Compatibility alias; implementation is pipeline.gates."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.gates')
