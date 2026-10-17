"""Compatibility entry for the explicit formal transport; no installation."""
from pipeline.wire_schema import subset, WIRE_UNSUPPORTED
from pipeline.model_pool import CapabilityClient as CompatibleClient

def install():
    return CompatibleClient
