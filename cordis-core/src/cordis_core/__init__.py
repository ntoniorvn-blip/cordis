"""Cordis Core: a persistent, model-agnostic cognitive runtime."""

__version__ = "0.4.0"

from .runtime import (
    COGNITIVE_IR_SCHEMA,
    STATE_SCHEMA,
    CordisRuntime,
    CordisValidationError,
)
from .contracts import (
    DIFFICULTY_PROFILE_SCHEMA,
    PLAN_SCHEMA,
    STEP_RESULT_SCHEMA,
    TASK_CONTRACT_SCHEMA,
    WorkflowValidationError,
    validate_difficulty_profile,
    validate_plan,
    validate_step_result,
    validate_task_contract,
)
from .difficulty import assess_difficulty
from .intake import build_task_contract

__all__ = [
    "COGNITIVE_IR_SCHEMA",
    "STATE_SCHEMA",
    "CordisRuntime",
    "CordisValidationError",
    "DIFFICULTY_PROFILE_SCHEMA",
    "PLAN_SCHEMA",
    "STEP_RESULT_SCHEMA",
    "TASK_CONTRACT_SCHEMA",
    "WorkflowValidationError",
    "validate_difficulty_profile",
    "validate_plan",
    "validate_step_result",
    "validate_task_contract",
    "assess_difficulty",
    "build_task_contract",
    "__version__",
]
