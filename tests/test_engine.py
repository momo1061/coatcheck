"""Round-trip, placeholder handling, streaming and vault behaviour."""

import json
import os
import random
import stat

import pytest

from coatcheck import BRACKETS, Coatcheck, Vault, mask, restore
from tests._fixtures import VISA, make_id

SAMPLE = (
    "张三 手机13800138000，备用 +86 138-0013-8000，邮箱 Zhang@Example.com / zhang@example.com，\n"
    f"身份证 {make_id()} 卡号 {VISA}，服务器 10.1.2.3，password=hunter2hunter2，车牌京A·12345。\n"
)


# --- the core guarantee ----------------------------------------------------------


def test_roundtrip_sample():
    cc = Coatcheck()
    masked = cc.mask(SAMPLE)
    assert "13800138000" not in masked and "hunter2" not in masked and VISA not in masked
    assert cc.restore(masked) == SAMPLE


def test_same_value_same_placeholder():
    cc = Coatcheck()
    out = cc.mask("13800138000 and 13800138000 and 13900139000")
    assert out == "<PHONE_1> and <PHONE_1> and <PHONE_2>"


def test_variants_get_own_placeholder_by_default_and_restore_exactly():
    cc = Coatcheck()
    out = cc.mask("A@B.com a@b.com")
    assert out == "<EMAIL_1> <EMAIL_2>"
    assert cc.restore(out) == "A@B.com a@b.com"


def test_merge_variants_shares_placeholder_and_restores_first_form():
    cc = Coatcheck(merge_variants=True)
    out = cc.mask("A@B.com a@b.com 138 0013 8000 13800138000")
    assert out == "<EMAIL_1> <EMAIL_1> <PHONE_1> <PHONE_1>"
    assert cc.restore(out) == "A@B.com A@B.com 138 0013 8000 138 0013 8000"


def test_multi_turn_shares_numbering():
    cc = Coatcheck()
    a = cc.mask("call 13800138000")
    b = cc.mask("or 13900139000, again 13800138000")
    assert a == "call <PHONE_1>"
    assert b == "or <PHONE_2>, again <PHONE_1>"
    assert cc.restore(a + " | " + b) == "call 13800138000 | or 13900139000, again 13800138000"


def test_module_level_helpers():
    masked, vault = mask("a@b.com")
    assert masked == "<EMAIL_1>"
    assert restore("mail <EMAIL_1>", vault) == "mail a@b.com"


@pytest.mark.parametrize("style", sorted(BRACKETS))
def test_all_bracket_styles_roundtrip(style):
    cc = Coatcheck(brackets=BRACKETS[style])
    m = cc.mask(SAMPLE)
    o, c = BRACKETS[style]
    assert f"{o}PHONE_1{c}" in m
    assert cc.restore(m) == SAMPLE


def test_bad_brackets():
    with pytest.raises(ValueError):
        Coatcheck(brackets=("", ">"))
    with pytest.raises(ValueError):
        Coatcheck(brackets=("(a", ")"))
    with pytest.raises(ValueError):
        Coatcheck(brackets=("< ", ">"))


# --- text that already looks like a placeholder ---------------------------------


def test_lookalike_not_in_vault_is_never_reissued():
    cc = Coatcheck()
    out = cc.mask("doc says <PHONE_1> here, call 13800138000")
    # PHONE_1 is reserved because the input already uses it, so the real number gets PHONE_2
    assert out == "doc says <PHONE_1> here, call <PHONE_2>"
    # the lookalike is not in the vault, so restore leaves it alone
    assert cc.restore(out) == "doc says <PHONE_1> here, call 13800138000"


def test_lookalike_literal_survives_when_id_already_issued():
    cc = Coatcheck()
    first = cc.mask("call 13800138000")  # issues PHONE_1
    second = cc.mask("template: <PHONE_1>")  # a literal that collides
    assert first == "call <PHONE_1>"
    assert second != "template: <PHONE_1>"
    assert cc.restore(second) == "template: <PHONE_1>"


def test_lookalike_next_to_real_value_roundtrips_exactly():
    cc = Coatcheck()
    text = "<PHONE_1> then 13800138000"
    out = cc.mask(text)
    assert out == "<PHONE_1> then <PHONE_2>"
    assert cc.restore(out) == text


# --- tolerant restore ---------------------------------------------------------------


@pytest.mark.parametrize("variant", ["<PHONE_1>", "< PHONE_1 >", "<phone_1>", "<Phone_1>", "<\tPHONE_1\n>"])
def test_restore_tolerates_model_reformatting(variant):
    cc = Coatcheck()
    cc.mask("13800138000")
    assert cc.restore(f"x {variant} y") == "x 13800138000 y"


def test_unknown_placeholders_untouched():
    cc = Coatcheck()
    cc.mask("13800138000")
    assert cc.restore("<PHONE_2> <EMAIL_1> <FOO>") == "<PHONE_2> <EMAIL_1> <FOO>"


def test_restore_is_single_pass():
    cc = Coatcheck()
    cc.vault.issue("EMAIL", "k", "<PHONE_1>")  # a value that itself looks like a placeholder
    cc.vault.issue("PHONE", "p", "SECRET")
    assert cc.restore("<EMAIL_1>") == "<PHONE_1>"


def test_restore_with_empty_vault_is_noop():
    assert Coatcheck().restore("<PHONE_1>") == "<PHONE_1>"


def test_restore_obj_handles_json_safely():
    cc = Coatcheck()
    cc.vault.issue("SECRET", "k", 'pa"ss\\word')
    raw = json.dumps({"a": ["<SECRET_1>", 3, None], "<SECRET_1>": {"b": "<SECRET_1>"}})
    # restoring raw JSON text corrupts it ...
    with pytest.raises(json.JSONDecodeError):
        json.loads(cc.restore(raw))
    # ... restoring the parsed object does not
    out = cc.restore_obj(json.loads(raw))
    assert out == {"a": ['pa"ss\\word', 3, None], 'pa"ss\\word': {"b": 'pa"ss\\word'}}


# --- streaming -------------------------------------------------------------------------


def _stream(cc, text, sizes):
    sr = cc.stream_restorer()
    out, i = [], 0
    for n in sizes:
        out.append(sr.feed(text[i : i + n]))
        i += n
    out.append(sr.feed(text[i:]))
    out.append(sr.flush())
    return "".join(out)


def test_stream_equals_one_shot_for_every_split_point():
    cc = Coatcheck()
    cc.mask(SAMPLE)
    reply = "好的：<PHONE_1>、< EMAIL_1 >、<ID_CARD_1>；未知 <PHONE_9>；孤立 < 与 <PHO 结尾 <"
    want = cc.restore(reply)
    for cut in range(len(reply) + 1):
        assert _stream(cc, reply, [cut]) == want, cut


def test_stream_char_by_char_and_random_chunks():
    cc = Coatcheck()
    cc.mask(SAMPLE)
    reply = "a<PHONE_1>b<EMAIL_2>c<<PHONE_1>>d<PHONE_1" + "x" * 50 + "<SECRET_1>"
    want = cc.restore(reply)
    assert _stream(cc, reply, [1] * len(reply)) == want
    rng = random.Random(7)
    for _ in range(200):
        sizes = [rng.randint(1, 9) for _ in range(rng.randint(0, 30))]
        assert _stream(cc, reply, sizes) == want


def test_stream_does_not_hold_back_plain_text():
    cc = Coatcheck()
    cc.mask("13800138000")
    sr = cc.stream_restorer()
    assert sr.feed("hello world ") == "hello world "
    assert sr.feed("<PHO") == ""  # could still become a placeholder
    assert sr.feed("NE_1> ok") == "13800138000 ok"


def test_stream_holds_back_at_most_bounded_tail():
    cc = Coatcheck()
    cc.mask("13800138000")
    sr = cc.stream_restorer()
    out = sr.feed("<" + "A" * 500)  # not a placeholder: must be released
    assert len(out) > 400


def test_stream_with_other_brackets():
    cc = Coatcheck(brackets=BRACKETS["double"])
    cc.mask("13800138000")
    reply = "x {{PHONE_1}} y {{ PHONE_1 }} z {{PHO"
    want = cc.restore(reply)
    for cut in range(len(reply) + 1):
        assert _stream(cc, reply, [cut]) == want


# --- fuzz: the guarantee -----------------------------------------------------------------

_ATOMS = [
    "13800138000", "+86 138-0013-8000", "a@b.com", "A@B.COM", make_id(), VISA, "10.1.2.3",
    "password=hunter2hunter2", "京A12345", "sk-ant-api03-abcdefghijklmnopqrstuvwx",
    "<PHONE_1>", "<EMAIL_9>", "< SECRET_2 >", "<", ">", "<<", ">>", "{{PHONE_1}}", "[X_1]",
    "PHONE_1", "<phone_1>", "\n", "\r\n", " ", "\t", "中文", "😀", "é", "​", "\x00", "%s", "\\",
    "'", '"', "{}", "$1", "&amp;",
]


@pytest.mark.parametrize("style", ["angle", "square", "double"])
def test_fuzz_roundtrip_is_exact(style):
    rng = random.Random(20240601)
    for _ in range(400):
        text = "".join(rng.choice(_ATOMS) for _ in range(rng.randint(0, 14)))
        cc = Coatcheck(brackets=BRACKETS[style])
        masked = cc.mask(text)
        back = cc.restore(masked)
        assert back == text, (text, masked, back)


def test_fuzz_masked_text_contains_no_original_values():
    rng = random.Random(1)
    # (text in the input, the sensitive part that must not survive masking)
    secrets = [
        ("13800138000", "13800138000"),
        ("password=hunter2hunter2", "hunter2hunter2"),
        (VISA, VISA),
        (make_id(), make_id()),
        ("10.1.2.3", "10.1.2.3"),
    ]
    filler = [("word", None), ("中文", None), ("<PHONE_1>", None)]
    for _ in range(200):
        picks = [rng.choice(secrets + filler) for _ in range(rng.randint(1, 10))]
        masked = Coatcheck().mask(" ".join(p[0] for p in picks))
        for _, sensitive in secrets:
            assert sensitive not in masked


def test_masking_already_masked_text_still_roundtrips():
    cc = Coatcheck()
    once = cc.mask(SAMPLE)
    twice = cc.mask(once)  # every placeholder is now a known id, so each is wrapped as a literal
    assert twice != once
    assert cc.restore(twice) == once


# --- vault ------------------------------------------------------------------------------------


def test_vault_save_load_roundtrip(tmp_path):
    cc = Coatcheck()
    masked = cc.mask(SAMPLE)
    p = tmp_path / "v.json"
    cc.vault.save(str(p))
    v2 = Vault.load(str(p))
    assert restore(masked, v2) == SAMPLE
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["coatcheck_vault"] == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_vault_file_is_private_and_leaves_no_temp_files(tmp_path):
    cc = Coatcheck()
    cc.mask("13800138000")
    p = tmp_path / "v.json"
    cc.vault.save(str(p))
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert [x.name for x in tmp_path.iterdir()] == ["v.json"]


def test_vault_continues_numbering_after_reload(tmp_path):
    cc = Coatcheck()
    cc.mask("13800138000 13900139000")
    p = tmp_path / "v.json"
    cc.vault.save(str(p))
    cc2 = Coatcheck(vault=Vault.load(str(p)))
    assert cc2.mask("13700137000 13800138000") == "<PHONE_3> <PHONE_1>"


def test_vault_rejects_garbage(tmp_path):
    for bad in ['{"x": 1}', "[]", '{"coatcheck_vault": 2, "entries": {}}', '{"coatcheck_vault": 1, "entries": {"A_1": {}}}', "not json"]:
        p = tmp_path / "bad.json"
        p.write_text(bad)
        with pytest.raises(ValueError):
            Vault.load(str(p))


def test_vault_save_failure_keeps_old_file(tmp_path):
    cc = Coatcheck()
    cc.mask("13800138000")
    p = tmp_path / "v.json"
    cc.vault.save(str(p))
    before = p.read_text(encoding="utf-8")
    from coatcheck.vault import Entry

    cc.vault._entries["X_1"] = Entry("X", "k", object())  # value is not JSON-serializable
    with pytest.raises(TypeError):
        cc.vault.save(str(p))
    assert p.read_text(encoding="utf-8") == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["v.json"]


# --- scan options -----------------------------------------------------------------------------------


def test_ignore_marker_only_in_scan_not_in_mask():
    text = "tel 13800138000 # coatcheck:ignore\nother 13900139000\n"
    cc = Coatcheck()
    assert [f.value for f in cc.scan(text, honor_ignore=True)] == ["13900139000"]
    # text sent to a model must never be able to opt out of masking
    assert "13800138000" not in cc.mask(text)


def test_overlap_resolution_is_deterministic():
    text = f"{make_id()} 13800138000 a@b.com"
    a = [(f.label, f.start) for f in Coatcheck().scan(text)]
    b = [(f.label, f.start) for f in Coatcheck().scan(text)]
    assert a == b
