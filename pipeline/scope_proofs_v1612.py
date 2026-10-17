"""Compatibility alias; implementation is pipeline.scope_proofs."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.scope_proofs')
