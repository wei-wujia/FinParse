"""Compatibility alias; implementation is transport_schema."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('transport_schema')
