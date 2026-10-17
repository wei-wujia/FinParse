"""Compatibility alias; implementation is pipeline.cell_evidence."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.cell_evidence')
