"""Vault: the mapping between placeholders and the original values."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from typing import Dict, Iterator, Tuple

VAULT_VERSION = 1


@dataclass(frozen=True)
class Entry:
    label: str
    key: str  # normalized form, used to give equal values the same placeholder
    value: str  # first-seen original text, what restore() writes back


class Vault:
    """Placeholder id ("PHONE_1") -> original value.

    The same entity (same label, same normalized key) always gets the same id,
    so an LLM can tell that two mentions are the same phone number or email.
    """

    def __init__(self) -> None:
        self._entries: Dict[str, Entry] = {}
        self._index: Dict[Tuple[str, str], str] = {}
        self._counters: Dict[str, int] = {}

    # -- queries -------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, pid: object) -> bool:
        return pid in self._entries

    def __iter__(self) -> Iterator[str]:
        return iter(self._entries)

    def get(self, pid: str) -> "Entry | None":
        return self._entries.get(pid)

    def items(self):
        return self._entries.items()

    # -- mutation --------------------------------------------------------------

    def issue(self, label: str, key: str, value: str) -> str:
        """Return the id for (label, key), creating it on first sight."""
        pid = self._index.get((label, key))
        if pid is not None:
            return pid
        n = self._counters.get(label, 0) + 1
        self._counters[label] = n
        pid = f"{label}_{n}"
        self._entries[pid] = Entry(label, key, value)
        self._index[(label, key)] = pid
        return pid

    def reserve(self, label: str, n: int) -> None:
        """Make sure ids up to LABEL_n are never issued.

        Used when the text being masked already contains something that looks
        like a placeholder, so a literal "<PHONE_1>" in the input can never be
        mistaken for one of ours.
        """
        if n > self._counters.get(label, 0):
            self._counters[label] = n

    # -- persistence -----------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "coatcheck_vault": VAULT_VERSION,
            "counters": dict(self._counters),
            "entries": {
                pid: {"label": e.label, "key": e.key, "value": e.value}
                for pid, e in self._entries.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Vault":
        if not isinstance(data, dict) or data.get("coatcheck_vault") != VAULT_VERSION:
            raise ValueError("not a coatcheck vault (missing or unsupported version)")
        v = cls()
        try:
            for pid, e in data["entries"].items():
                entry = Entry(e["label"], e["key"], e["value"])
                v._entries[pid] = entry
                v._index[(entry.label, entry.key)] = pid
            v._counters = {k: int(n) for k, n in data.get("counters", {}).items()}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError(f"corrupt vault: {exc!r}") from None
        for pid, e in v._entries.items():
            n = int(pid.rsplit("_", 1)[1])
            if n > v._counters.get(e.label, 0):
                v._counters[e.label] = n
        return v

    def save(self, path: str) -> None:
        """Write the vault as JSON, readable only by the current user.

        The file holds the original sensitive values in plain text. It is
        written to a temp file and renamed, so a crash never leaves a
        half-written vault.
        """
        directory = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(prefix=".coatcheck-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
                f.write("\n")
            try:
                os.chmod(tmp, 0o600)
            except OSError:  # e.g. FAT or some network mounts
                pass
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @classmethod
    def load(cls, path: str) -> "Vault":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
