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
from .structured import (
    mask_csv,
    mask_json,
    mask_lines,
    restore_csv,
    restore_json,
    restore_lines,
)
from .vault import Vault, VaultConflict

__version__ = "0.2.0"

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
    "mask_csv",
    "mask_json",
    "mask_lines",
    "redact",
    "restore",
    "restore_csv",
    "restore_json",
    "restore_lines",
    "__version__",
]
