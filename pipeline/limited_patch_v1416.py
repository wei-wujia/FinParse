"""Compatibility alias; implementation is pipeline.limited_patch."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.limited_patch')
