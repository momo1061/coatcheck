"""Structured input: JSON, CSV and line-oriented logs.

The cases that matter most are the ones where naive text substitution produces
something that looks fine but is not: a restored value containing a quote, a
value whose escaped and raw forms differ, and a CSV cell that needs quoting once
it holds a placeholder.
"""

import csv
import json

import pytest

from coatcheck import Coatcheck
from coatcheck.structured import (
    mask_csv,
    mask_json,
    mask_lines,
    restore_csv,
    restore_json,
    restore_lines,
)

DOC = '{\n  "user": "alice",\n  "phone": "13800138000",\n  "note": "call 13912345678"\n}'


def test_json_mask_keeps_indentation_and_key_order():
    masked = mask_json(DOC, Coatcheck())
    assert '"phone": "<PHONE_1>"' in masked
    assert mask_json(DOC, Coatcheck()).splitlines()[0] == "{"
    assert list(json.loads(masked)) == ["user", "phone", "note"]


def test_json_round_trip_is_byte_exact_for_ordinary_values():
    cc = Coatcheck()
    assert restore_json(mask_json(DOC, cc), cc) == DOC


def test_json_keys_are_left_alone_by_default():
    doc = '{"13800138000": "13800138000"}'
    masked = mask_json(doc, Coatcheck())
    assert json.loads(masked) == {"13800138000": "<PHONE_1>"}


def test_json_keys_can_be_masked_on_request():
    doc = '{"13800138000": 1}'
    masked = mask_json(doc, Coatcheck(), mask_keys=True)
    assert list(json.loads(masked)) == ["<PHONE_1>"]


def test_json_restore_escapes_a_value_that_contains_a_quote():
    # The URL password detector accepts quotes, so this puts a quote-bearing value
    # in the vault. Restoring it by plain text substitution would end the JSON
    # string early; the value has to be re-encoded.
    src = '{"dsn": "postgres://u:pa\\"ss@host/db"}'
    cc = Coatcheck()
    masked = mask_json(src, cc)
    assert "<SECRET_1>" in masked
    restored = restore_json(masked, cc)
    assert json.loads(restored)["dsn"] == json.loads(src)["dsn"]
    assert restored == src


def test_json_untouched_strings_keep_their_own_escaping():
    # Only changed strings are re-encoded, so an escaped CJK string elsewhere in
    # the document stays exactly as the file wrote it.
    doc = '{"name": "\\u4e2d\\u6587", "phone": "13800138000"}'
    masked = mask_json(doc, Coatcheck())
    assert '"\\u4e2d\\u6587"' in masked
    assert "<PHONE_1>" in masked


def test_json_handles_nested_structures_and_arrays():
    doc = '{"rows": [{"tel": "13800138000"}, {"tel": "13912345678"}]}'
    cc = Coatcheck()
    masked = mask_json(doc, cc)
    payload = json.loads(masked)
    assert payload["rows"][0]["tel"] == "<PHONE_1>"
    assert payload["rows"][1]["tel"] == "<PHONE_2>"
    assert restore_json(masked, cc) == doc


def test_json_rejects_an_unterminated_string():
    with pytest.raises(ValueError, match="unterminated JSON string"):
        mask_json('{"a": "oops}', Coatcheck())


def test_json_restore_with_an_empty_vault_is_a_no_op():
    assert restore_json(DOC, Coatcheck()) == DOC


# --- CSV -----------------------------------------------------------------------


def test_csv_masks_every_cell():
    doc = "name,phone\nalice,13800138000\n"
    masked = mask_csv(doc, Coatcheck())
    assert masked == "name,phone\nalice,<PHONE_1>\n"


def test_csv_round_trip_is_byte_exact():
    doc = 'name,phone,note\nalice,13800138000,ok\nbob,13912345678,"a, b"\n'
    cc = Coatcheck()
    assert restore_csv(mask_csv(doc, cc), cc) == doc


def test_csv_keeps_crlf_line_endings():
    doc = "a,b\r\n1,13800138000\r\n"
    masked = mask_csv(doc, Coatcheck())
    assert "\r\n" in masked
    assert masked.count("\n") == masked.count("\r\n")


def test_csv_requotes_a_cell_that_needs_it_after_restoring():
    # The restored value contains a comma, so it must come back quoted.
    doc = 'v\n"13800138000, ext 2"\n'
    cc = Coatcheck()
    masked = mask_csv(doc, cc)
    assert masked == 'v\n"<PHONE_1>, ext 2"\n'
    restored = restore_csv(masked, cc)
    assert list(csv.reader(restored.splitlines(True)))[1] == ["13800138000, ext 2"]


# --- lines ---------------------------------------------------------------------


def test_lines_masks_each_line_and_keeps_line_endings():
    doc = "first 13800138000\r\nsecond a@b.com\nthird nothing"
    cc = Coatcheck()
    masked = mask_lines(doc, cc)
    assert masked.startswith("first <PHONE_1>\r\n")
    assert masked.endswith("third nothing")
    assert restore_lines(masked, cc) == doc


def test_lines_does_not_see_a_pem_block_because_it_is_line_local():
    # Documented trade-off: per-line isolation means structures spanning lines are
    # invisible. The default text mode does find this one.
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
    cc = Coatcheck()
    assert mask_lines(pem, cc) == pem
    assert cc.mask(pem) != pem


def test_lines_of_a_vault_less_restore_is_a_no_op():
    doc = "anything 13800138000\n"
    assert restore_lines(doc, Coatcheck()) == doc
