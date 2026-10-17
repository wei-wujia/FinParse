"""Compatibility alias; implementation is pipeline.response_replay."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.response_replay')
