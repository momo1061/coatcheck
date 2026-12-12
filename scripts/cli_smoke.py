"""Smoke-test the installed ``coatcheck`` command with a real round-trip.

Exercises the paths that unit tests reach in-process but that a user actually
types: the stdout pipe and the ``-o`` file route, for both ``mask`` and
``restore``. Inputs are deliberately CRLF-bearing and end without a trailing
newline, so a platform that translates newlines on the way through would fail
here. Both sides are compared as raw bytes, because byte-exact reversibility is
the promise the tool makes.

Kept cross-platform on purpose: the CI matrix runs this on Linux and Windows,
where line endings and path separators differ.

Usage: python scripts/cli_smoke.py
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CMD = ["coatcheck"]

# CRLF plus a final line with no terminating newline: both are things a naive
# text-mode pipeline would silently rewrite.
ORIGINAL = "call 13800138000 or a@b.com\r\nsecond line, no trailing newline"

SECRETS = (b"13800138000", b"a@b.com")


def run(args, stdin=b""):
    return subprocess.run(CMD + args, input=stdin, capture_output=True)


def fail(msg):
    print(f"cli smoke: FAILED - {msg}", file=sys.stderr)
    return 1


def main():
    if not shutil.which(CMD[0]):
        print("cli smoke: FAILED - coatcheck command not found; run `pip install -e .` first", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        vault = str(tmp_path / "v.json")

        # 1. Pipe route: mask then restore, nothing but bytes on stdout.
        masked = run(["mask", "-q", "-V", vault], ORIGINAL.encode("utf-8"))
        if masked.returncode != 0:
            return fail(f"mask exited {masked.returncode}: {masked.stderr.decode('utf-8', 'replace')}")
        for secret in SECRETS:
            if secret in masked.stdout:
                return fail(f"mask left a value in the output: {masked.stdout!r}")

        restored = run(["restore", "-q", "-V", vault], masked.stdout)
        if restored.returncode != 0:
            return fail(f"restore exited {restored.returncode}: {restored.stderr.decode('utf-8', 'replace')}")
        if restored.stdout != ORIGINAL.encode("utf-8"):
            return fail(f"pipe round-trip changed the bytes: in={ORIGINAL.encode('utf-8')!r} out={restored.stdout!r}")

        # 2. File route via -o, which is where BOM/newline handling differs from the pipe.
        src = tmp_path / "in.txt"
        src.write_bytes(ORIGINAL.encode("utf-8"))
        masked_path = tmp_path / "m.txt"
        back_path = tmp_path / "back.txt"
        for args in (
            ["mask", "-q", str(src), "-V", vault, "-o", str(masked_path)],
            ["restore", "-q", str(masked_path), "-V", vault, "-o", str(back_path)],
        ):
            r = run(args)
            if r.returncode != 0:
                return fail(f"{args[0]} -o exited {r.returncode}: {r.stderr.decode('utf-8', 'replace')}")
        if back_path.read_bytes() != src.read_bytes():
            return fail(f"file round-trip changed the bytes: in={src.read_bytes()!r} out={back_path.read_bytes()!r}")

        # 3. Exit codes the docs promise: 0 when nothing is found, 1 when something is.
        clean = tmp_path / "clean.txt"
        clean.write_bytes(b"nothing sensitive here\n")
        r = run(["scan", "-q", str(clean)])
        if r.returncode != 0:
            return fail(f"scan on a clean file exited {r.returncode}, expected 0")

        dirty = tmp_path / "dirty.txt"
        dirty.write_bytes(b"call 13800138000\n")
        r = run(["scan", "-q", str(dirty)])
        if r.returncode != 1:
            return fail(f"scan on a file with a phone number exited {r.returncode}, expected 1")

        # The masked output must itself scan clean: placeholders must not be
        # re-detected, or a masked file could never be committed or re-scanned.
        r = run(["scan", "-q", str(masked_path)])
        if r.returncode != 0:
            return fail(f"masked output is not scan-clean: {r.stdout.decode('utf-8', 'replace')}")

        # 4. Structured input: a JSON document must stay parseable at every step and
        # come back byte-identical, which is what --as json exists for.
        doc = tmp_path / "doc.json"
        doc.write_bytes(b'{\n  "phone": "13800138000",\n  "note": "ok"\n}\n')
        masked_doc = tmp_path / "doc.masked.json"
        back_doc = tmp_path / "doc.back.json"
        json_vault = str(tmp_path / "jv.json")
        for args in (
            ["mask", "-q", "--as", "json", str(doc), "-V", json_vault, "-o", str(masked_doc)],
            ["restore", "-q", "--as", "json", str(masked_doc), "-V", json_vault, "-o", str(back_doc)],
        ):
            r = run(args)
            if r.returncode != 0:
                return fail(f"{args[0]} --as json exited {r.returncode}: {r.stderr.decode('utf-8', 'replace')}")
        try:
            json.loads(masked_doc.read_text(encoding="utf-8"))
        except ValueError as exc:
            return fail(f"masked JSON is not parseable: {exc}")
        if back_doc.read_bytes() != doc.read_bytes():
            return fail("json round-trip changed the bytes")

    print("cli smoke: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
