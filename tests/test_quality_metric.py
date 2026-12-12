"""Pin the matching rule used by scripts/measure_quality.py.

That script decides whether a detector change helped or hurt, so a bug in the
matching would quietly make every later judgement wrong. These tests fix the rule
in place: what counts as found, what counts as wrong, and what counts as missed.
"""

import importlib.util
import os

import pytest

from coatcheck.detectors import Finding

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_metric():
    path = os.path.join(ROOT, "scripts", "measure_quality.py")
    spec = importlib.util.spec_from_file_location("measure_quality_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mq = _load_metric()


def finding(label, start, end):
    return Finding(label, start, end, "", 0, "")


def test_exact_range_with_right_label_is_one_true_positive():
    s = mq.score([finding("PHONE", 0, 5)], [(0, 5, "PHONE")])
    assert (s.tp, s.fp, s.fn, s.exact, s.partial, s.mismatched) == (1, 0, 0, 1, 0, 0)


def test_overlapping_range_still_counts_but_is_not_exact():
    # Swallowing one extra character is not a miss, but it is worth reporting,
    # because it changes the masked output.
    s = mq.score([finding("PHONE", 0, 6)], [(0, 5, "PHONE")])
    assert (s.tp, s.fp, s.fn, s.exact, s.partial) == (1, 0, 0, 0, 1)


def test_wrong_label_is_a_false_positive_and_a_miss_at_once():
    # "Found something there but called it an email" must not be scored as a hit:
    # the placeholder type reaches the model, so the label is part of the answer.
    s = mq.score([finding("EMAIL", 0, 26)], [(0, 26, "PHONE")])
    assert (s.tp, s.fp, s.fn, s.mismatched) == (0, 1, 1, 1)


def test_finding_outside_every_span_is_a_false_positive():
    s = mq.score([finding("PHONE", 0, 5), finding("IP", 20, 25)], [(0, 5, "PHONE")])
    assert (s.tp, s.fp, s.fn) == (1, 1, 0)


def test_span_with_no_finding_is_a_miss():
    s = mq.score([], [(0, 5, "PHONE"), (9, 14, "EMAIL")])
    assert (s.tp, s.fp, s.fn) == (0, 0, 2)


def test_two_spans_can_be_hit_in_reading_order():
    findings = [finding("PHONE", 0, 5), finding("EMAIL", 9, 14)]
    spans = [(0, 5, "PHONE"), (9, 14, "EMAIL")]
    s = mq.score(findings, spans)
    assert (s.tp, s.fp, s.fn, s.exact) == (2, 0, 0, 2)


def test_markers_are_stripped_and_offsets_are_computed(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("a [[PHONE:13800138000]] b [[EMAIL:a@b.com]]", encoding="utf-8")
    sample = mq.load_sample(str(path))
    assert sample.text == "a 13800138000 b a@b.com"
    assert sample.spans == [(2, 13, "PHONE"), (16, 23, "EMAIL")]


def test_markers_may_span_lines(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("[[PRIVATE_KEY:-----BEGIN-----\nbody\n-----END-----]]", encoding="utf-8")
    sample = mq.load_sample(str(path))
    assert sample.spans == [(0, len(sample.text), "PRIVATE_KEY")]
    assert "\n" in sample.text


def test_unclosed_marker_is_rejected_rather_than_guessed(tmp_path):
    path = tmp_path / "broken.txt"
    path.write_text("a [[PHONE:13800138000 b", encoding="utf-8")
    with pytest.raises(ValueError, match="marker"):
        mq.load_sample(str(path))


def test_literal_double_bracket_is_rejected(tmp_path):
    path = tmp_path / "literal.txt"
    path.write_text("this text really has [[square brackets]] in it", encoding="utf-8")
    with pytest.raises(ValueError, match="marker"):
        mq.load_sample(str(path))


def test_shipped_corpus_loads_and_is_non_trivial():
    samples = mq.load_corpus()
    assert len(samples) >= 10
    labels = {label for s in samples for _, _, label in s.spans}
    # Every built-in label should be exercised by at least one sample, or the
    # corpus silently stops guarding that detector.
    assert labels == {
        "API_KEY",
        "BANK_CARD",
        "EMAIL",
        "ID_CARD",
        "IP",
        "JWT",
        "PHONE",
        "PLATE",
        "PRIVATE_KEY",
        "SECRET",
        "TEL",
        "USCC",
    }
