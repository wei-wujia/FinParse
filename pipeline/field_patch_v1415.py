"""Compatibility alias; implementation is pipeline.reference_patch."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.reference_patch')
