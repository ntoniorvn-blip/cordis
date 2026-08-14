"""Optional Socratic boundary review for CORDIS Goal Mode."""

from .review import (
    BOUNDARY_REVIEW_SCHEMA,
    GOAL_MODE_SCHEMA,
    SOCRATES_REQUEST_SCHEMA,
    CordisGoalMode,
    CordisSocrates,
    SocratesError,
)

__all__ = [
    "BOUNDARY_REVIEW_SCHEMA",
    "GOAL_MODE_SCHEMA",
    "SOCRATES_REQUEST_SCHEMA",
    "CordisGoalMode",
    "CordisSocrates",
    "SocratesError",
]

__version__ = "0.6.0"
