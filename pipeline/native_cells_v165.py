"""Compatibility alias; implementation is pipeline.native_cells."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.native_cells')
