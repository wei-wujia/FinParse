"""Compatibility alias; implementation is pipeline.business_program."""
import sys
from importlib import import_module
sys.modules[__name__] = import_module('pipeline.business_program')
