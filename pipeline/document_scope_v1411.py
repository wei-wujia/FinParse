"""Compatibility alias; implementation is pipeline.document_scope."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.document_scope')
