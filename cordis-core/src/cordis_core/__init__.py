"""Cordis Core: a persistent, model-agnostic cognitive runtime."""

__version__ = "0.1.1"

from .runtime import (
    COGNITIVE_IR_SCHEMA,
    STATE_SCHEMA,
    CordisRuntime,
    CordisValidationError,
)

__all__ = [
    "COGNITIVE_IR_SCHEMA",
    "STATE_SCHEMA",
    "CordisRuntime",
    "CordisValidationError",
    "__version__",
]
