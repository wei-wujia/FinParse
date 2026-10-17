"""Compatibility alias; implementation is pipeline.atomic_protocol."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module("pipeline.atomic_protocol")
