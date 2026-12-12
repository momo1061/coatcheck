"""Mask and restore structured input: JSON, CSV, and line-oriented logs.

Free text can be masked in place. A JSON document cannot: a restored value that
contains a quote, a backslash or a newline would break the structure if it were
substituted as raw text. The helpers here keep the document valid.

The asymmetry between mask and restore is deliberate and worth knowing:

* Both decode each JSON string, change it, and re-encode it. Working on the raw
  literal would be tidier but wrong: masking ``"pa\\"ss"`` would put the escaped
  form in the vault, and restoring would escape the backslash a second time.
* Only strings that actually change are re-encoded, so indentation, key order
  and the untouched parts of the document survive. A changed string is re-emitted
  with ``ensure_ascii=False``, which means a file that escaped non-ASCII as
  ``\\uXXXX`` comes back with those characters literal.
* Round-trips are byte-exact when the values contain no characters that need
  escaping, which covers the usual case of phone numbers and card numbers.

``csv`` and ``lines`` re-serialize by nature, so their output is normalized
rather than byte-identical. Both are documented that way.
"""

from __future__ import annotations

import csv
import io
import json
from typing import TYPE_CHECKING, Iterator, List, Tuple

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .engine import Coatcheck

_JSON_WS = " \t\r\n"


def _json_string_spans(text: str) -> Iterator[Tuple[int, int]]:
    """(start, end) of every JSON string literal in ``text``, quotes included.

    Hand-written rather than parser-based: ``json.loads`` gives the decoded
    values but no offsets, and the whole point here is to edit the original text
    without reformatting it. Only string boundaries have to be tracked, and the
    only rule that matters for that is how a backslash escapes the next character.
    """
    i = 0
    n = len(text)
    while i < n:
        if text[i] != '"':
            i += 1
            continue
        start = i
        i += 1
        while i < n:
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                i += 1
                yield start, i
                break
            i += 1
        else:
            raise ValueError("unterminated JSON string starting at offset %d" % start)


def _is_object_key(text: str, end: int) -> bool:
    """True when the string literal ending at ``end`` is followed by a colon."""
    i = end
    n = len(text)
    while i < n and text[i] in _JSON_WS:
        i += 1
    return i < n and text[i] == ":"


def mask_json(text: str, cc: "Coatcheck", mask_keys: bool = False) -> str:
    """Mask sensitive values inside JSON strings, leaving the layout alone.

    Object keys are left alone unless ``mask_keys`` is set: masking a key renames
    the field for whoever reads the JSON next, which is almost never wanted.

    Each string is decoded before masking, so the vault records the real value
    rather than its escaped form. Substituting on the raw literal instead looks
    tidier but is wrong: masking ``"pa\\"ss"`` would store ``pa\\"ss`` and restore
    would then escape the backslash again, turning it into ``pa\\\\\\"ss``. Only
    strings that actually contain something get re-encoded, so untouched parts of
    the document keep their original formatting.
    """
    parts: List[str] = []
    last = 0
    for start, end in _json_string_spans(text):
        if not mask_keys and _is_object_key(text, end):
            continue
        raw = text[start:end]
        try:
            value = json.loads(raw)
        except ValueError:  # not a valid string literal; leave it untouched
            continue
        masked = cc.mask(value)
        if masked == value:
            continue
        parts.append(text[last:start])
        parts.append(json.dumps(masked, ensure_ascii=False))
        last = end
    parts.append(text[last:])
    return "".join(parts)


def restore_json(text: str, cc: "Coatcheck") -> str:
    """Put the original values back and keep the document valid.

    This is the case ``restore_obj`` is for: decoding first means a value that
    contains a quote, backslash or newline is escaped on the way back in, instead
    of ending the string early and corrupting everything after it.
    """
    if not len(cc.vault):
        return text
    parts: List[str] = []
    last = 0
    for start, end in _json_string_spans(text):
        raw = text[start:end]
        try:
            value = json.loads(raw)
        except ValueError:  # a literal that is not a valid string escape
            continue
        restored = cc.restore(value)
        if restored == value:
            continue
        parts.append(text[last:start])
        parts.append(json.dumps(restored, ensure_ascii=False))
        last = end
    parts.append(text[last:])
    return "".join(parts)


def _csv_rows(text: str) -> List[List[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


def _csv_text(rows: List[List[str]], original: str) -> str:
    # Preserve the file's line ending rather than imposing the platform default.
    ending = "\r\n" if "\r\n" in original else "\n"
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=ending).writerows(rows)
    return buffer.getvalue()


def mask_csv(text: str, cc: "Coatcheck") -> str:
    """Mask every cell.

    Cells are re-quoted by the csv module where needed, so the output is
    normalized: a field that had no quotes but now contains a masked value with a
    comma gets them. Header rows are masked like any other row.
    """
    rows = _csv_rows(text)
    return _csv_text([[cc.mask(cell) for cell in row] for row in rows], text)


def restore_csv(text: str, cc: "Coatcheck") -> str:
    """Restore every cell, re-quoting whatever the original value requires."""
    if not len(cc.vault):
        return text
    rows = _csv_rows(text)
    return _csv_text([[cc.restore(cell) for cell in row] for row in rows], text)


def mask_lines(text: str, cc: "Coatcheck") -> str:
    """Mask each line independently, keeping its line ending.

    The point is isolation: a line that confuses a detector cannot affect the
    rest of the file, which is what you want for logs. The cost is that anything
    spanning lines is invisible here, so a PEM private key block will not be
    found -- use the default text mode for input that might contain one.
    """
    return "".join(cc.mask(line) for line in text.splitlines(True))


def restore_lines(text: str, cc: "Coatcheck") -> str:
    """Restore each line independently, keeping its line ending."""
    if not len(cc.vault):
        return text
    return "".join(cc.restore(line) for line in text.splitlines(True))
