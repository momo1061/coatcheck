"""Check-digit algorithms used to cut false positives.

Every function takes the raw candidate string and returns True only when the
check digit is correct. None of them raise on bad input.
"""

from __future__ import annotations

import datetime as _dt

# --- Luhn (ISO/IEC 7812), used by payment cards ------------------------------


def luhn_ok(digits: str) -> bool:
    if not digits.isascii() or not digits.isdigit() or len(digits) < 2:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# --- Chinese resident identity card, GB 11643-1999 ---------------------------

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK = "10X98765432"


def cn_id_check_char(first17: str) -> str:
    s = sum((ord(c) - 48) * w for c, w in zip(first17, _ID_WEIGHTS))
    return _ID_CHECK[s % 11]


def cn_id_ok(value: str) -> bool:
    """18-digit resident ID: valid birth date and ISO 7064 MOD 11-2 check."""
    if len(value) != 18 or not value[:17].isascii() or not value[:17].isdigit():
        return False
    try:
        birth = _dt.date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
    except ValueError:
        return False
    if birth.year < 1900 or birth > _dt.date.today():
        return False
    return cn_id_check_char(value[:17]) == value[17].upper()


# --- Unified Social Credit Code, GB 32100-2015 -------------------------------

USCC_CHARSET = "0123456789ABCDEFGHJKLMNPQRTUWXY"  # 31 chars, no I O S V Z
_USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def uscc_check_char(first17: str) -> str:
    s = sum(USCC_CHARSET.index(c) * w for c, w in zip(first17, _USCC_WEIGHTS))
    return USCC_CHARSET[(31 - s % 31) % 31]


def uscc_ok(value: str) -> bool:
    value = value.upper()
    if len(value) != 18 or any(c not in USCC_CHARSET for c in value):
        return False
    return uscc_check_char(value[:17]) == value[17]
