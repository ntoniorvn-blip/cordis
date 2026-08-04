"""Local tool and capability registry for the CORDIS cognitive runtime."""

from .store import CAPABILITY_INDEX_SCHEMA, CapabilityError, CapabilityIndex

__version__ = "0.5.0"

__all__ = ["CAPABILITY_INDEX_SCHEMA", "CapabilityError", "CapabilityIndex", "__version__"]
