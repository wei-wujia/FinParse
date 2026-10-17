"""Compatibility alias; implementation is pipeline.legacy_live."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.legacy_live')
