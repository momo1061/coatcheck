"""Measure how often coatcheck flags text that contains no sensitive data.

    python scripts/measure_false_positives.py                  # random digits + Python stdlib
    python scripts/measure_false_positives.py PATH [PATH ...]  # also scan your own corpus

Two kinds of input, because they answer different questions:

1. Uniformly random digit strings. Every hit is a false positive by construction,
   so the rate is what the validators (1[3-9] prefix, issuer range, Luhn) cost.
   The seed is fixed, so the numbers are reproducible.
2. A directory of text you believe is clean (default: the Python standard library).
   Hits are listed by label with a few examples. Read them: some are true positives
   (an author's e-mail address in a comment), some are not.
"""

import argparse
import collections
import os
import random
import sys
import sysconfig
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from coatcheck import Coatcheck  # noqa: E402

SKIP_DIRS = {"__pycache__", "site-packages", "dist-packages", ".git", "node_modules"}


def random_digits(samples, seed):
    cc = Coatcheck()
    rng = random.Random(seed)
    print(f"random digit strings, seed {seed}, {samples} per length")
    for n in (11, 16, 18, 19):
        by_label = collections.Counter()
        flagged = 0
        for _ in range(samples):
            s = "".join(rng.choice("0123456789") for _ in range(n))
            labels = {f.label for f in cc.scan(s)}
            flagged += bool(labels)
            by_label.update(labels)
        print(f"  {n:2d} digits: {flagged / samples:6.2%} flagged  {dict(by_label)}")


def corpus(paths, examples):
    cc = Coatcheck()
    counts = collections.Counter()
    shown = collections.defaultdict(list)
    files = size = 0
    start = time.perf_counter()
    for root in paths:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                path = os.path.join(dirpath, name)
                try:
                    with open(path, encoding="utf-8") as f:
                        text = f.read()
                except (OSError, UnicodeDecodeError):
                    continue
                files += 1
                size += len(text.encode("utf-8"))
                for f in cc.scan(text):
                    counts[f.label] += 1
                    if len(shown[f.label]) < examples:
                        ctx = text[max(0, f.start - 28) : f.end + 8].replace("\n", " / ")
                        shown[f.label].append((os.path.relpath(path, root), ctx))
    secs = time.perf_counter() - start
    print(f"\ncorpus: {files} files, {size / 1e6:.1f} MB, {secs:.1f}s; findings: {dict(counts)}")
    for label in counts:
        print(f"  -- {label} ({counts[label]})")
        for rel, ctx in shown[label]:
            print(f"     {rel[:34]:34s} {ctx[:110]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*", help="directories of text believed to be clean (default: Python stdlib)")
    ap.add_argument("--samples", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--examples", type=int, default=5, help="examples to print per label")
    args = ap.parse_args()
    random_digits(args.samples, args.seed)
    corpus(args.paths or [sysconfig.get_paths()["stdlib"]], args.examples)


if __name__ == "__main__":
    main()
