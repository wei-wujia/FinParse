"""Compatibility alias; implementation is pipeline.complex_evidence."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.complex_evidence')
