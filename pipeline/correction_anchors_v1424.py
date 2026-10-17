"""Compatibility alias; implementation is pipeline.correction_anchors."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.correction_anchors')
