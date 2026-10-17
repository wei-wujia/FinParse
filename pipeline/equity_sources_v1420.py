"""Compatibility alias; implementation is pipeline.equity_sources."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.equity_sources')
