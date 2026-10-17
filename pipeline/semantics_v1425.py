"""Compatibility alias; implementation is pipeline.field_semantics."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.field_semantics')
