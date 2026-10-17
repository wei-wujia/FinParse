"""Compatibility alias; implementation is pipeline.agreement_sources."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.agreement_sources')
