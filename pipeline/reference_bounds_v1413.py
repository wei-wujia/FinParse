"""Compatibility alias; implementation is pipeline.reference_bounds."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.reference_bounds')
