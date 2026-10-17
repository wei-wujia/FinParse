"""Compatibility alias; implementation is pipeline.rule_candidates."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.rule_candidates')
