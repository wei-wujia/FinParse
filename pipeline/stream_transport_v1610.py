"""Compatibility alias; implementation is pipeline.stream_transport."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.stream_transport')
