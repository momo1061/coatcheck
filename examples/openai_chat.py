"""Mask -> real chat model -> restore, streaming, stdlib only.

Run:

    export OPENAI_API_KEY=...            # any OpenAI-compatible key
    python examples/openai_chat.py "联系 13800138000 或 a@b.com，帮我回一条短信"

With no argument it reads the text from stdin:

    echo "call me on 13912345678" | python examples/openai_chat.py

Any endpoint that speaks the OpenAI chat-completions API works. Point
OPENAI_BASE_URL at it and OPENAI_MODEL at the model name:

    export OPENAI_BASE_URL=http://localhost:11434/v1
    export OPENAI_MODEL=qwen2.5:7b

The point of the example is the last part: the reply is restored *while it
arrives*, so a placeholder that the model streams as "<PHO" + "NE_1>" still
comes back as the real number. Nothing is buffered to the end.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

from coatcheck import Coatcheck

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"

SYSTEM = """\
You are a helpful assistant.

The user's message may contain placeholders such as <PHONE_1>, <EMAIL_2> or
<SECRET_3>. Each stands for a real value that was removed before the text
reached you. You cannot see those values, and you do not need to.

Copy every placeholder back exactly as written, character for character. Do not
translate it, renumber it, split it, lowercase it, reformat it, wrap it in other
punctuation, or explain it. To refer to someone's phone number, write <PHONE_1>.
"""


def stream_completion(base_url, api_key, model, messages):
    """Yield content deltas from an OpenAI-compatible streaming chat endpoint."""
    body = json.dumps({"model": model, "messages": messages, "stream": True}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[len("data:") :].strip()
            if payload == "[DONE]":
                return
            try:
                event = json.loads(payload)
            except ValueError:
                continue  # a keep-alive or a comment line
            for choice in event.get("choices") or []:
                piece = (choice.get("delta") or {}).get("content")
                if piece:
                    yield piece


def read_input(args):
    if args.file:
        # utf-8-sig because Windows editors like to add a BOM.
        with open(args.file, encoding="utf-8-sig") as f:
            return f.read()
    if args.text:
        return " ".join(args.text)
    return sys.stdin.read()


def fail(message):
    print("openai_chat: " + message, file=sys.stderr)
    return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("text", nargs="*", help="text to send (default: read stdin)")
    parser.add_argument("-f", "--file", help="read the text from this file instead")
    parser.add_argument(
        "-V",
        "--vault",
        help="save the placeholder mapping here, so the reply can be restored again later",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL,
        help="OpenAI-compatible API root (default: $OPENAI_BASE_URL or %s)" % DEFAULT_BASE_URL,
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL,
        help="model name (default: $OPENAI_MODEL or %s)" % DEFAULT_MODEL,
    )
    parser.add_argument("--show-masked", action="store_true", help="print what the model actually sees")
    args = parser.parse_args()

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return fail("set OPENAI_API_KEY first; any OpenAI-compatible key works together with --base-url")

    text = read_input(args)
    if not text.strip():
        return fail("no input text: pass it as an argument, with -f, or on stdin")

    cc = Coatcheck()
    found = len(cc.scan(text))
    masked = cc.mask(text)

    if args.vault:
        cc.vault.save(args.vault)
        print("openai_chat: masked %d value(s); mapping saved to %s" % (found, args.vault), file=sys.stderr)
    else:
        print(
            "openai_chat: masked %d value(s); mapping kept in memory only, pass -V to save it" % found,
            file=sys.stderr,
        )

    if args.show_masked:
        print("--- what the model sees ---\n" + masked + "\n", file=sys.stderr)

    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": masked},
    ]

    print("--- reply, with placeholders restored as they arrive ---", file=sys.stderr)
    restorer = cc.stream_restorer()
    try:
        for piece in stream_completion(args.base_url, api_key, args.model, messages):
            out = restorer.feed(piece)
            if out:
                sys.stdout.write(out)
                sys.stdout.flush()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        return fail("HTTP %s from %s: %s" % (exc.code, args.base_url, detail))
    except urllib.error.URLError as exc:
        return fail("cannot reach %s: %s" % (args.base_url, exc.reason))
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        return 130

    tail = restorer.flush()
    if tail:
        sys.stdout.write(tail)
        sys.stdout.flush()
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
