"""Adversarial-input timing check for coatcheck's regexes.

Run this before shipping any new or changed pattern:

    python scripts/adversarial_check.py            # every payload
    python scripts/adversarial_check.py --list     # names only

Each payload runs in its own process with a hard timeout, because a regex that
backtracks catastrophically cannot be interrupted from inside Python. A payload
fails if it takes longer than SLOW_SECONDS, is killed by the timeout, or does
not round-trip (restore(mask(x)) == x). Exit code 0 means every payload passed.
"""

import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLOW_SECONDS = 3.0
TIMEOUT_SECONDS = 30


def payloads():
    n = 100_000
    return {
        "digits": "1" * 200_000,
        "digits+space": "1 " * n,
        "letters": "a" * 200_000,
        "at-signs": "a@" * 50_000,
        "dotted": "a." * n,
        "dotted-then-at": "a." * n + "@",
        "dashed": "a-" * n,
        "underscored": "a_" * n,
        "plus-one": "+1 " * 50_000,
        "plus-one-dash": "+1-" * 50_000,
        "plus-parens": "+(1)" * 30_000,
        "plus-86": "+86 " * 50_000,
        "mobile-groups": "138 0013 " * 30_000,
        "400-": "400-" * 40_000,
        "010-": "010-" * 40_000,
        "(010)": "(010) " * 30_000,
        "password-colon": "password: " * 20_000,
        "password-eq": "password=" * 30_000,
        "password-eq-value": "password=aaaaa" * 20_000,
        "password-quote": 'password="' * 30_000,
        "token=1": "token=1" * 30_000,
        "cn-password": "密码：" * 50_000,
        "bearer": "bearer " * 40_000,
        "bearer-long": "bearer " + "a" * n,
        "scheme": "a://" * 50_000,
        "scheme-user": "a://b:" * 40_000,
        "scheme-user-pw": "x://u:" * 40_000,
        "email-chain": "u@a." * 50_000,
        "email-dash": "u@" + "a-" * n,
        "email-dots": "u@" + "a." * n,
        "email-ish": "a@b" * 50_000,
        "ipv6-colons": "::" * n,
        "ipv6-1:": "1:" * n,
        "ipv6-a:a:": "a:a:" * n,
        "ipv6-1::": "1::" * 50_000,
        "ipv6-ffff:": "ffff:" * 40_000,
        "colon-zero": "0:" * 50_000,
        "ipv4-dots": "1.1.1." * 40_000,
        "ipv4-trailing-dot": "1.2.3.4." * 30_000,
        "ipv4-255": "255." * 50_000,
        "ipv4-spaced": "1.2.3.4 " * 30_000,
        "plate": "京A12345" * 30_000,
        "plate-short": "京A" * 60_000,
        "plate-space": "京A 1" * 50_000,
        "pem-headers-only": "-----BEGIN A PRIVATE KEY-----" * 10_000,
        "pem-no-end": "-----BEGIN PRIVATE KEY-----\n" * 2_000,
        "pem-many-blocks": ("-----BEGIN PRIVATE KEY-----\n" + "x" * 50 + "\n") * 3_000,
        "akia": "AKIA" * 50_000,
        "ghp": "ghp_" * 50_000,
        "sk-ant": "sk-ant-" * 40_000,
        "sk-long": "sk-" + "a" * 200_000,
        "xoxb": "xoxb-" * 40_000,
        "hf": "hf_" * 60_000,
        "jwt-dots": "eyJaaaaaaaa." * 20_000,
        "jwt-two-parts": "eyJaaaaaaaa.eyJaaaaaaaa." * 10_000,
        "jwt-long": "eyJ" + "a" * n,
        "uscc": "91350100M000100Y4" * 20_000,
        "id17": "11010519900307123" * 20_000,
        "id-x": "1" * 17 + "X" * n,
        "card-dash": "4111-" * 50_000,
        "card-space": "4111 1111 " * 30_000,
        "card-4111": "4111 " * 40_000,
        "angle-open": "<" * n,
        "angle-spaced": "< " * 50_000,
        "unicode": "é" * n,
        "emoji": "😀" * n,
        "zero-width": "\u200b" * n,
        "nul": "\x00" * n,
        "newlines": "\n" * n,
        "crlf": "\r\n" * n,
    }


def run_one(name):
    from coatcheck import Coatcheck

    text = payloads()[name]
    cc = Coatcheck()
    t = time.perf_counter()
    masked = cc.mask(text)
    mask_s = time.perf_counter() - t
    t = time.perf_counter()
    exact = cc.restore(masked) == text
    restore_s = time.perf_counter() - t
    print(f"{mask_s:.3f} {restore_s:.3f} {int(exact)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--one", metavar="NAME", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.one:
        run_one(args.one)
        return 0
    names = list(payloads())
    if args.list:
        print("\n".join(names))
        return 0

    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src") + os.pathsep + os.environ.get("PYTHONPATH", ""))
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    bad = 0
    worst = (0.0, "")
    for name in names:
        try:
            r = subprocess.run(
                [sys.executable, os.path.abspath(__file__), "--one", name],
                capture_output=True, text=True, timeout=TIMEOUT_SECONDS, env=env,
            )
        except subprocess.TimeoutExpired:
            print(f"FAIL  {name:20s} killed after {TIMEOUT_SECONDS}s")
            bad += 1
            continue
        try:
            mask_s, restore_s, exact = r.stdout.split()
            mask_s, restore_s = float(mask_s), float(restore_s)
        except ValueError:
            print(f"FAIL  {name:20s} crashed: {r.stderr.strip().splitlines()[-1:] or r.returncode}")
            bad += 1
            continue
        worst = max(worst, (mask_s, name))
        if exact != "1":
            print(f"FAIL  {name:20s} restore(mask(x)) != x")
            bad += 1
        elif max(mask_s, restore_s) > SLOW_SECONDS:
            print(f"FAIL  {name:20s} slow: mask {mask_s:.2f}s restore {restore_s:.2f}s")
            bad += 1
    print(f"{len(names) - bad}/{len(names)} payloads passed; slowest mask: {worst[1]} {worst[0]:.2f}s")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
