"""The masking engine: scan, mask, restore, and a restorer for streamed output."""

from __future__ import annotations

import bisect
import re
from typing import Any, Iterable, List, Optional, Sequence, Set, Tuple

from .detectors import BUILTIN_DETECTORS, Detector, Finding, all_labels
from .vault import Vault

IGNORE_MARKER = "coatcheck:ignore"
LITERAL = "LITERAL"  # label for placeholder-lookalikes that were already in the input

BRACKETS = {
    "angle": ("<", ">"),
    "square": ("[", "]"),
    "brace": ("{", "}"),
    "double": ("{{", "}}"),
}

_BODY = r"\s*([A-Za-z0-9_]+)\s*"
_PARTIAL_BODY = re.compile(r"\s*[A-Za-z0-9_]*\s*")
_CREDENTIAL_LABELS = {"SECRET", "API_KEY", "PRIVATE_KEY", "JWT"}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def resolve_overlaps(findings: Iterable[Finding], text_len: int) -> List[Finding]:
    """Keep a non-overlapping subset: higher priority first, then longer, then earlier."""
    ordered = sorted(findings, key=lambda f: (-f.priority, -(f.end - f.start), f.start))
    taken = bytearray(text_len)
    kept: List[Finding] = []
    for f in ordered:
        if taken.find(1, f.start, f.end) != -1:
            continue
        taken[f.start : f.end] = b"\x01" * (f.end - f.start)
        kept.append(f)
    kept.sort(key=lambda f: f.start)
    return kept


def line_col(text: str, offsets: Sequence[int]) -> List[Tuple[int, int]]:
    """Map character offsets to 1-based (line, column) pairs."""
    starts = [0]
    for m in re.finditer(r"\n", text):
        starts.append(m.end())
    out = []
    for off in offsets:
        i = bisect.bisect_right(starts, off) - 1
        out.append((i + 1, off - starts[i] + 1))
    return out


def redact(finding: Finding) -> str:
    """A short form of the value that is safe to show in logs and CI output."""
    v = finding.value
    if finding.label in _CREDENTIAL_LABELS:
        return f"[hidden, {len(v)} chars]"
    if len(v) <= 8:
        return "*" * len(v)
    return v[:2] + "*" * min(len(v) - 4, 8) + v[-2:]


# --------------------------------------------------------------------------- #
# engine
# --------------------------------------------------------------------------- #


class Coatcheck:
    """Mask sensitive values with stable placeholders, and put them back later.

    >>> cc = Coatcheck()
    >>> cc.mask("call 13800138000 or mail a@b.com")
    'call <PHONE_1> or mail <EMAIL_1>'
    >>> cc.restore("Please call <PHONE_1>.")
    'Please call 13800138000.'

    One instance keeps one vault, so repeated mask() calls (for example the
    turns of a chat) share numbering and one restore() undoes all of them.
    """

    def __init__(
        self,
        *,
        only: Optional[Iterable[str]] = None,
        skip: Iterable[str] = (),
        extra: Iterable[Detector] = (),
        allow: Iterable[str] = (),
        brackets: Tuple[str, str] = BRACKETS["angle"],
        merge_variants: bool = False,
        vault: Optional[Vault] = None,
    ) -> None:
        detectors = list(BUILTIN_DETECTORS) + list(extra)
        known = set(all_labels(detectors))
        only_set: Optional[Set[str]] = set(only) if only is not None else None
        skip_set = set(skip)
        for name in (only_set or set()) | skip_set:
            if name not in known:
                raise ValueError(f"unknown label {name!r}; known labels: {', '.join(sorted(known))}")
        if only_set is not None:
            detectors = [d for d in detectors if d.label in only_set]
        self.detectors: List[Detector] = [d for d in detectors if d.label not in skip_set]
        self.allow = frozenset(allow)
        self.merge_variants = merge_variants
        self.vault = vault if vault is not None else Vault()

        self.open, self.close = brackets
        if not self.open or not self.close:
            raise ValueError("brackets must be two non-empty strings")
        if re.search(r"[A-Za-z0-9_\s]", self.open + self.close):
            raise ValueError("brackets must not contain letters, digits, '_' or whitespace")
        self._re = re.compile(re.escape(self.open) + _BODY + re.escape(self.close))

    # -- scanning ----------------------------------------------------------------

    def scan(self, text: str, *, honor_ignore: bool = False) -> List[Finding]:
        """Return non-overlapping findings in reading order.

        With honor_ignore=True, a line that contains "coatcheck:ignore" is
        skipped. Only use that for reports. mask() never honors it, because
        text sent to a model may come from an untrusted source.
        """
        found: List[Finding] = []
        for det in self.detectors:
            for f in det.finditer(text):
                if f.value in self.allow or f.key in self.allow:
                    continue
                found.append(f)
        kept = resolve_overlaps(found, len(text))
        if honor_ignore and IGNORE_MARKER in text:
            skipped = {
                i + 1
                for i, ln in enumerate(text.split("\n"))
                if IGNORE_MARKER in ln
            }
            pos = line_col(text, [f.start for f in kept])
            kept = [f for f, (ln, _) in zip(kept, pos) if ln not in skipped]
        return kept

    # -- masking -----------------------------------------------------------------

    def _lookalikes(self, text: str) -> List[Finding]:
        """Handle input that already contains something shaped like our placeholders.

        An id we have not issued is reserved so we never issue it later. An id
        that is already in the vault would be restored by mistake, so it is
        wrapped as a LITERAL entry and comes back byte for byte.
        """
        out: List[Finding] = []
        for m in self._re.finditer(text):
            pid = m.group(1).upper()
            head, _, tail = pid.rpartition("_")
            if not head or not tail.isdigit():
                continue
            if pid in self.vault:
                out.append(Finding(LITERAL, m.start(), m.end(), m.group(), 0, m.group()))
            else:
                self.vault.reserve(head, int(tail))
        return out

    def mask(self, text: str) -> str:
        findings = self.scan(text)
        literals = self._lookalikes(text)
        chosen = resolve_overlaps(findings + literals, len(text))
        parts: List[str] = []
        pos = 0
        for f in chosen:
            key = f.key if self.merge_variants and f.label != LITERAL else f.value
            pid = self.vault.issue(f.label, key, f.value)
            parts.append(text[pos : f.start])
            parts.append(f"{self.open}{pid}{self.close}")
            pos = f.end
        parts.append(text[pos:])
        return "".join(parts)

    # -- restoring ---------------------------------------------------------------

    def restore(self, text: str) -> str:
        """Replace every known placeholder. Unknown ones are left untouched.

        Matching tolerates spaces inside the brackets and lower-case ids,
        because models sometimes reformat them. Replacement is a single pass,
        so a restored value that looks like a placeholder is not expanded again.
        """
        if not self.vault:
            return text

        def repl(m: "re.Match[str]") -> str:
            entry = self.vault.get(m.group(1).upper())
            return entry.value if entry is not None else m.group(0)

        return self._re.sub(repl, text)

    def restore_obj(self, obj: Any) -> Any:
        """restore() applied to every string (keys and values) in parsed JSON.

        Use this on structured model output instead of restoring the raw JSON
        text: a restored value that contains a quote or backslash would
        otherwise corrupt the JSON.
        """
        if isinstance(obj, str):
            return self.restore(obj)
        if isinstance(obj, list):
            return [self.restore_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {self.restore_obj(k): self.restore_obj(v) for k, v in obj.items()}
        return obj

    def stream_restorer(self) -> "StreamRestorer":
        return StreamRestorer(self)

    # -- internals for StreamRestorer ----------------------------------------

    def _is_partial(self, tail: str) -> bool:
        o, c = self.open, self.close
        if len(tail) < len(o):
            return o.startswith(tail)
        if not tail.startswith(o):
            return False
        rest = tail[len(o) :]
        end = _PARTIAL_BODY.match(rest).end()  # type: ignore[union-attr]
        left = rest[end:]
        return left == "" or (len(left) < len(c) and c.startswith(left))


class StreamRestorer:
    """Restore placeholders in model output that arrives in arbitrary chunks.

    A placeholder can be split across chunks ("<PHO" + "NE_1>"). feed() holds
    back only a trailing fragment that could still turn into a placeholder, and
    flush() releases whatever is left. The vault must be complete before the
    stream starts.
    """

    def __init__(self, cc: Coatcheck) -> None:
        self._cc = cc
        self._buf = ""
        longest = max((len(p) for p in cc.vault), default=0)
        self._cap = len(cc.open) + len(cc.close) + longest + 16

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        buf, n = self._buf, len(self._buf)
        first = self._cc.open[0]
        cut = n
        for i in range(max(0, n - self._cap), n):
            if buf[i] == first and self._cc._is_partial(buf[i:]):
                cut = i
                break
        ready, self._buf = buf[:cut], buf[cut:]
        return self._cc.restore(ready)

    def flush(self) -> str:
        out = self._cc.restore(self._buf)
        self._buf = ""
        return out


# --------------------------------------------------------------------------- #
# one-shot helpers
# --------------------------------------------------------------------------- #


def mask(text: str, **options: Any) -> Tuple[str, Vault]:
    """Mask text with a fresh vault. Returns (masked_text, vault)."""
    cc = Coatcheck(**options)
    return cc.mask(text), cc.vault


def restore(text: str, vault: Vault, **options: Any) -> str:
    """Restore text using a vault from mask() or Vault.load()."""
    return Coatcheck(vault=vault, **options).restore(text)
