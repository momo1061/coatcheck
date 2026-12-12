"""Measure precision and recall against the labeled corpus in corpus/.

`measure_false_positives.py` answers half the question: how often does it cry wolf
on text that is clean. This script answers the other half, and the more expensive
one: given text that *does* contain sensitive values, how many are found, and how
many hits are wrong. Both move whenever a detector changes, so run this before and
after editing a regex instead of judging by feel.

    python scripts/measure_quality.py                   # report
    python scripts/measure_quality.py --check           # validate the corpus only
    python scripts/measure_quality.py --json out.json   # save a machine-readable run
    python scripts/measure_quality.py --compare base.json
                                                        # diff against a saved run

Corpus format
-------------
Every `corpus/*.txt` is ordinary text with the sensitive values wrapped in markers:

    联系 [[PHONE:13800138000]] 或 [[EMAIL:a@b.com]]

The markers are stripped and their contents become the labeled spans, so offsets
are computed rather than hand-maintained. A literal `[[` cannot appear in corpus
text; the loader rejects that instead of guessing what was meant.

Matching rule
-------------
A finding matches a span when the two ranges overlap and the labels agree. A range
that overlaps a span but carries the wrong label counts as a false positive *and* a
false negative, and is reported separately as a label mismatch: "it found something
there, but called it the wrong thing" is a different bug from "it missed it".

The corpus deliberately contains hard cases the current detectors get wrong -
version strings shaped like IPs, function parameters shaped like passwords,
international numbers with decimals. A poor baseline is expected and useful: this
is a regression ruler, not a report card.
"""

import argparse
import collections
import json
import os
import re
import sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from coatcheck import Coatcheck  # noqa: E402
from coatcheck.detectors import Finding  # noqa: E402
from coatcheck.engine import line_col, redact  # noqa: E402

CORPUS_DIR = os.path.join(ROOT, "corpus")
MARKER = re.compile(r"\[\[([A-Z][A-Z0-9_]*):(.+?)\]\]", re.S)

Span = Tuple[int, int, str]  # start, end, label


class Sample(NamedTuple):
    name: str
    text: str
    spans: List[Span]


class Score(NamedTuple):
    tp: int
    fp: int
    fn: int
    exact: int
    partial: int
    mismatched: int

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


def load_sample(path: str) -> Sample:
    """Read one corpus file, strip the markers, and return text plus labeled spans."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()

    pieces: List[str] = []
    spans: List[Span] = []
    seen = 0  # length of the clean text built so far
    last = 0
    for m in MARKER.finditer(raw):
        prefix = raw[last : m.start()]
        pieces.append(prefix)
        seen += len(prefix)
        value = m.group(2)
        spans.append((seen, seen + len(value), m.group(1)))
        pieces.append(value)
        seen += len(value)
        last = m.end()
    pieces.append(raw[last:])
    text = "".join(pieces)

    if "[[" in text or "]]" in text:
        bad = text.index("[[") if "[[" in text else text.index("]]")
        ln, _ = line_col(text, [bad])[0]
        raise ValueError(
            f"{os.path.basename(path)}:{ln}: unbalanced or malformed marker "
            f"(expected [[LABEL:value]]); a literal '[[' is not allowed"
        )
    for i, (s, _, label) in enumerate(spans):
        if not re.match(r"^[A-Z][A-Z0-9_]*$", label):
            raise ValueError(f"{os.path.basename(path)}: bad label {label!r}")
    ordered = sorted(spans)
    for (s1, e1, l1), (s2, e2, l2) in zip(ordered, ordered[1:]):
        if s2 < e1:
            ln, _ = line_col(text, [s1])[0]
            raise ValueError(
                f"{os.path.basename(path)}:{ln}: span {l1} overlaps span {l2}; "
                f"the corpus must not require one value to be two things at once"
            )
    return Sample(os.path.basename(path), text, spans)


def load_corpus(directory: str = CORPUS_DIR) -> List[Sample]:
    if not os.path.isdir(directory):
        raise SystemExit(f"corpus directory not found: {directory}")
    names = sorted(n for n in os.listdir(directory) if n.endswith(".txt"))
    if not names:
        raise SystemExit(f"no corpus/*.txt files in {directory}")
    return [load_sample(os.path.join(directory, n)) for n in names]


def score(findings: Sequence[Finding], spans: Sequence[Span]) -> Score:
    """Match findings against gold spans. See the module docstring for the rule."""
    exact_spans = set()
    used = [False] * len(spans)
    exact = partial = mismatched = 0
    matched_finding = [False] * len(findings)

    # Pass 1: identical ranges with the right label. Most hits should land here.
    key_map: Dict[Tuple[int, int, str], List[int]] = collections.defaultdict(list)
    for i, (s, e, label) in enumerate(spans):
        key_map[(s, e, label)].append(i)
    for fi, f in enumerate(findings):
        bucket = key_map.get((f.start, f.end, f.label))
        if bucket:
            si = bucket.pop()
            used[si] = True
            exact_spans.add(si)
            exact += 1
            matched_finding[fi] = True

    # Pass 2: overlapping ranges with the right label.
    for fi, f in enumerate(findings):
        if matched_finding[fi]:
            continue
        for si, (s, e, label) in enumerate(spans):
            if used[si] or label != f.label:
                continue
            if f.start < e and s < f.end:
                used[si] = True
                matched_finding[fi] = True
                partial += 1
                break

    # Pass 3: overlapping but mislabeled - count it, do not consume the span.
    for fi, f in enumerate(findings):
        if matched_finding[fi]:
            continue
        for si, (s, e, label) in enumerate(spans):
            if used[si] or label == f.label:
                continue
            if f.start < e and s < f.end:
                mismatched += 1
                break

    tp = exact + partial
    fp = len(findings) - tp
    fn = sum(1 for u in used if not u)
    return Score(tp, fp, fn, exact, partial, mismatched)


def describe(text: str, start: int, end: int) -> str:
    ln, _ = line_col(text, [start])[0]
    return f"{ln}: {text[max(0, start - 24) : end + 24]!r}"


def report(samples: Sequence[Sample], cc: "Coatcheck") -> Tuple[Dict[str, Score], List[str]]:
    per_label: Dict[str, List[int]] = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    problems: List[str] = []
    total_bytes = 0
    total_spans = 0

    for sample in samples:
        total_bytes += len(sample.text.encode("utf-8"))
        total_spans += len(sample.spans)
        findings = cc.scan(sample.text)
        s = score(findings, sample.spans)
        acc = per_label["__all__"]
        for i, v in enumerate(s):
            acc[i] += v
        # Per-label attribution: credit a TP to its gold label, blame an FP on the
        # label the detector claimed, and a FN on the label that went missing.
        used = [False] * len(sample.spans)
        for f in findings:
            hit = None
            for si, (gs, ge, glabel) in enumerate(sample.spans):
                if used[si] or glabel != f.label:
                    continue
                if f.start < ge and gs < f.end:
                    used[si] = True
                    hit = si
                    break
            if hit is None:
                per_label[f.label][1] += 1
                where = " (wrong label for that span)" if any(
                    f.start < ge and gs < f.end for gs, ge, _ in sample.spans
                ) else ""
                problems.append(
                    f"FALSE POSITIVE {f.label:<12} {sample.name:<28} "
                    f"{describe(sample.text, f.start, f.end)}{where}"
                )
            else:
                per_label[f.label][0] += 1
                gs, ge, _ = sample.spans[hit]
                if (f.start, f.end) != (gs, ge):
                    per_label[f.label][4] += 1
        for si, (gs, ge, glabel) in enumerate(sample.spans):
            if not used[si]:
                per_label[glabel][2] += 1
                problems.append(
                    f"MISSED         {glabel:<12} {sample.name:<28} "
                    f"{describe(sample.text, gs, ge)}"
                )
        per_label["__all__"][4] += s[4]
        per_label["__all__"][5] += s[5]

    scores = {
        label: Score(v[0], v[1], v[2], v[3], v[4], v[5]) for label, v in per_label.items()
    }
    print(f"corpus: {len(samples)} files, {total_bytes / 1000:.1f} kB, {total_spans} labeled spans")
    print()
    print(f"  {'label':<13}{'gold':>5}{'found':>7}{'tp':>5}{'fp':>5}{'fn':>5}{'prec':>8}{'rec':>8}{'f1':>8}")
    print("  " + "-" * 63)
    for label in sorted(scores):
        if label == "__all__":
            continue
        s = scores[label]
        gold = s.tp + s.fn
        print(
            f"  {label:<13}{gold:>5}{s.tp + s.fp:>7}{s.tp:>5}{s.fp:>5}{s.fn:>5}"
            f"{s.precision:>8.1%}{s.recall:>8.1%}{s.f1:>8.1%}"
        )
    print("  " + "-" * 63)
    a = scores["__all__"]
    gold = a.tp + a.fn
    print(
        f"  {'TOTAL':<13}{gold:>5}{a.tp + a.fp:>7}{a.tp:>5}{a.fp:>5}{a.fn:>5}"
        f"{a.precision:>8.1%}{a.recall:>8.1%}{a.f1:>8.1%}"
    )
    if a.exact != a.tp:
        print(
            f"\n  boundaries: {a.exact} exact, {a.tp - a.exact} overlapping-but-different-range, "
            f"{a.mismatched} wrong label"
        )
    return scores, problems


def dump(scores: Dict[str, Score], problems: Sequence[str], path: str) -> None:
    payload = {
        "per_label": {k: v._asdict() for k, v in scores.items()},
        "problems": list(problems),
    }
    # LF everywhere: this file gets committed and compared, and .gitattributes keeps
    # the tree on LF, so a CRLF copy on Windows would only create spurious diffs.
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def compare(scores: Dict[str, Score], baseline_path: str) -> int:
    with open(baseline_path, encoding="utf-8") as f:
        base = json.load(f)["per_label"]
    print(f"\ncompared with {os.path.basename(baseline_path)}:")
    regressed = 0
    for label in sorted(set(scores) | set(base)):
        now = scores.get(label)
        was = base.get(label)
        if now is None or was is None:
            print(f"  {label:<13} only in one run")
            continue
        dtp, dfp, dfn = now.tp - was["tp"], now.fp - was["fp"], now.fn - was["fn"]
        if dtp or dfp or dfn:
            bits = []
            if dtp:
                bits.append(f"tp {dtp:+d}")
            if dfp:
                bits.append(f"fp {dfp:+d}")
            if dfn:
                bits.append(f"fn {dfn:+d}")
            flag = ""
            if dfp > 0 or dfn > 0:
                flag = "  <- worse"
                regressed += 1
            print(f"  {label:<13} {', '.join(bits)}{flag}")
    if not regressed:
        print("  no regressions (no label gained false positives or misses)")
    return 0 if not regressed else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--corpus", default=CORPUS_DIR, help="directory of corpus/*.txt")
    ap.add_argument("--check", action="store_true", help="validate the corpus and exit")
    ap.add_argument("--json", metavar="PATH", help="write results as JSON")
    ap.add_argument("--compare", metavar="PATH", help="diff against a saved JSON run")
    ap.add_argument("--show", type=int, default=0, help="print up to N problems per kind")
    args = ap.parse_args()

    try:
        samples = load_corpus(args.corpus)
    except ValueError as exc:
        print(f"corpus error: {exc}", file=sys.stderr)
        return 2
    if args.check:
        spans = sum(len(s.spans) for s in samples)
        print(f"corpus ok: {len(samples)} files, {spans} labeled spans")
        return 0

    cc = Coatcheck()
    scores, problems = report(samples, cc)
    if args.show:
        shown = 0
        for p in problems:
            if shown >= args.show:
                break
            print(p)
            shown += 1
        if len(problems) > shown:
            print(f"  ... {len(problems) - shown} more (use --show 0 for all)")
    if args.json:
        dump(scores, problems, args.json)
        print(f"\nwrote {args.json}")
    if args.compare:
        return compare(scores, args.compare)
    return 0


if __name__ == "__main__":
    sys.exit(main())
