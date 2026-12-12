"""coatcheck: reversible masking of sensitive data before it goes to an LLM."""

from .detectors import BUILTIN_DETECTORS, Detector, Finding, all_labels
from .engine import (
    BRACKETS,
    Coatcheck,
    StreamRestorer,
    line_col,
    mask,
    redact,
    restore,
)
from .vault import Vault, VaultConflict

__version__ = "0.1.0"

__all__ = [
    "BRACKETS",
    "BUILTIN_DETECTORS",
    "Coatcheck",
    "Detector",
    "Finding",
    "StreamRestorer",
    "Vault",
    "VaultConflict",
    "all_labels",
    "line_col",
    "mask",
    "redact",
    "restore",
    "__version__",
]
