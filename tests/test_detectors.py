"""Each detector: what it must catch, and what it must leave alone."""

import pytest

from coatcheck import Coatcheck
from tests._fixtures import AMEX, MASTERCARD, UNIONPAY16, UNIONPAY19, VISA, group4, make_id, make_uscc


def labels(text, **kw):
    return [(f.label, f.value) for f in Coatcheck(**kw).scan(text)]


def hits(text, label, **kw):
    return [v for (l, v) in labels(text, **kw) if l == label]


# --- phone ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("手机13800138000", "13800138000"),  # glued to CJK text
        ("call 13800138000.", "13800138000"),
        ("+86 13800138000", "+86 13800138000"),
        ("+8613800138000", "+8613800138000"),
        ("0086-13800138000", "0086-13800138000"),
        ("138 0013 8000", "138 0013 8000"),
        ("138-0013-8000", "138-0013-8000"),
        ("(13912345678)", "13912345678"),
    ],
)
def test_cn_mobile_positive(text, expected):
    assert hits(text, "PHONE") == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "12345678901",  # 12 is not a mobile prefix
        "23800138000",
        "138001380001",  # 12 digits
        "a13800138000",  # glued to a letter
        "13800138000a",
        "113800138000",
        "order 2013800138000999",
    ],
)
def test_cn_mobile_negative(text):
    assert hits(text, "PHONE") == []


def test_mobile_is_not_found_inside_longer_digit_run():
    assert labels("x 9913800138000 y") == []


def test_international_phone_requires_plus():
    assert hits("call +1 415 555 0132 now", "PHONE") == ["+1 415 555 0132"]
    assert hits("call +44 20 7946 0958", "PHONE") == ["+44 20 7946 0958"]
    assert hits("call 1 415 555 0132", "PHONE") == []
    assert hits("v+1 2", "PHONE") == []


def test_international_phone_does_not_swallow_a_decimal_point():
    # A lone dot with a one- or two-digit tail reads as a decimal point, which is
    # arithmetic rather than a phone grouping (AGENTS.md K10).
    assert hits("Decimal('+35236450.6')", "PHONE") == []
    assert hits("x = +35236450.6", "PHONE") == []
    # Real numbers group in threes, so several dots are still a phone number.
    assert hits("call +1.555.123.4567", "PHONE") == ["+1.555.123.4567"]


def test_landline_and_400():
    assert hits("tel 010-62345678", "TEL") == ["010-62345678"]
    assert hits("tel (021) 62345678", "TEL") == ["(021) 62345678"]
    assert hits("tel 0755-82345678", "TEL") == ["0755-82345678"]
    assert hits("hotline 400-820-8820", "TEL") == ["400-820-8820"]
    assert hits("hotline 4008208820", "TEL") == []  # bare 10 digits: too ambiguous
    assert hits("62345678", "TEL") == []  # no area code


# --- ID card -------------------------------------------------------------------


def test_id_card_positive():
    v = make_id()
    assert hits(f"身份证号{v}。", "ID_CARD") == [v]
    assert hits(f"id:{v.lower()}", "ID_CARD") == [v.lower()]


def test_id_card_negative():
    v = make_id()
    bad = v[:-1] + ("0" if v[-1] != "0" else "1")
    assert hits(bad, "ID_CARD") == []  # wrong check digit
    assert hits("1" + v, "ID_CARD") == []  # 19 digits
    assert hits("A" + v, "ID_CARD") == []
    assert hits(make_id("11010519901307123"), "ID_CARD") == []  # month 13


def test_id_card_beats_bank_card_on_overlap():
    v = make_id()
    out = labels(f"x {v} y")
    assert [l for l, _ in out] == ["ID_CARD"]


# --- bank cards ------------------------------------------------------------------


@pytest.mark.parametrize("card", [VISA, MASTERCARD, UNIONPAY16, UNIONPAY19, AMEX])
def test_cards_plain(card):
    assert hits(f"卡号{card}。", "BANK_CARD") == [card]


@pytest.mark.parametrize("sep", [" ", "-"])
def test_cards_grouped(sep):
    s = sep.join(VISA[i : i + 4] for i in range(0, 16, 4))
    assert hits(f"card {s}", "BANK_CARD") == [s]


def test_amex_4_6_5_grouping():
    s = f"{AMEX[:4]} {AMEX[4:10]} {AMEX[10:]}"
    assert hits(s, "BANK_CARD") == [s]


def test_unionpay_19_grouped_with_tail():
    s = group4(UNIONPAY19)  # 4 4 4 4 3
    assert hits(s, "BANK_CARD") == [s]


def test_card_negative():
    bad = VISA[:-1] + ("0" if VISA[-1] != "0" else "1")
    assert hits(bad, "BANK_CARD") == []  # Luhn fails
    assert hits("1234567890123456", "BANK_CARD") == []  # not a known issuer range
    assert hits("1" * 19, "BANK_CARD") == []
    assert hits("1749123456789012345", "BANK_CARD") == []  # snowflake-shaped id
    assert hits("0" * 16, "BANK_CARD") == []


# --- USCC ----------------------------------------------------------------------


def test_uscc_with_letters_needs_no_context():
    v = make_uscc()
    assert any(c.isalpha() for c in v)
    assert hits(f"公司 {v}", "USCC") == [v]


def _all_digit_uscc():
    for i in range(100):
        v = make_uscc(f"913501001234567{i:02d}")
        if v.isdigit():
            return v
    raise AssertionError("no all-digit USCC found")


def test_uscc_all_digits_needs_keyword():
    v = _all_digit_uscc()
    assert v.isdigit() and len(v) == 18
    assert hits(f"id {v}", "USCC") == []
    assert hits(f"统一社会信用代码：{v}", "USCC") == [v]
    assert hits(f"税号 {v}", "USCC") == [v]


def test_uscc_bad_check_char():
    v = make_uscc()
    bad = v[:-1] + ("0" if v[-1] != "0" else "1")
    assert hits(bad, "USCC") == []


# --- plate ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "plate",
    ["京A12345", "京A·12345", "沪AD12345", "粤B12345", "苏E1234警", "京A1234学", "渝A·F12345"],
)
def test_plate_positive(plate):
    assert hits(f"车牌{plate}。", "PLATE") == [plate]


@pytest.mark.parametrize("text", ["京A", "京AAAAAA", "我在京A12", "京I12345", "京O12345"])
def test_plate_negative(text):
    assert hits(text, "PLATE") == []


# --- email -----------------------------------------------------------------------


@pytest.mark.parametrize("addr", ["a@b.co", "first.last+tag@sub.example.com", "A_B-C%d@x-y.org", "u@xn--fiq228c.cn"])
def test_email_positive(addr):
    assert hits(f"mail {addr}, ok", "EMAIL") == [addr]


@pytest.mark.parametrize("text", ["@handle", "a@b", "a@.com", "a @b.com", "x@1"])
def test_email_negative(text):
    assert hits(text, "EMAIL") == []


def test_email_in_cjk_context():
    assert hits("邮箱：a@b.com，谢谢", "EMAIL") == ["a@b.com"]


# --- IP --------------------------------------------------------------------------


def test_ipv4():
    assert hits("host 10.1.2.3:8080", "IP") == ["10.1.2.3"]
    assert hits("192.168.0.1.", "IP") == ["192.168.0.1"]  # sentence end


@pytest.mark.parametrize(
    "text",
    [
        "127.0.0.1",
        "0.0.0.0",
        "255.255.255.255",
        "Chrome/120.0.0.0",
        "1.2.3",
        "256.1.1.1",
        "1.2.3.4.5",
        "x1.2.3.4",
        # A version or build number is not an address (AGENTS.md K4).
        "version 10.1.2.3",
        "build 2.0.1.5",
        "upgrade to version 2.0.1.5",
        "1.2.3.4-release",
        "shipped v10.1.2.3",
        # RFC 5737 reserves these three ranges for documentation and examples.
        "192.0.2.1",
        "198.51.100.7",
        "203.0.113.42",
    ],
)
def test_ipv4_negative(text):
    assert hits(text, "IP") == []


def test_a_real_address_beside_a_version_word_is_still_an_address():
    assert hits("version 1.0 on host 10.1.2.3", "IP") == ["10.1.2.3"]


def test_ipv6():
    assert hits("at 2001:db8::1 now", "IP") == ["2001:db8::1"]
    assert hits("fe80::1ff:fe23:4567:890a", "IP") == ["fe80::1ff:fe23:4567:890a"]
    assert hits("::1", "IP") == []
    assert hits("::", "IP") == []
    assert hits("12:30:45", "IP") == []  # a time of day
    assert hits("a:b", "IP") == []


# --- credentials -------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    [
        "sk-ant-api03-abcdefghijklmnopqrstuvwx",
        "sk-proj-abcdefghijklmnopqrstuvwxyz012345",
        "sk-abcdefghijklmnopqrstuvwxyz012345",
        "ghp_" + "a" * 36,
        "github_pat_" + "A1b2" * 16,
        "glpat-abcdefghij0123456789",
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "AIza" + "x" * 35,
        "xoxb-1234567890-abcdefghij",
        "sk_live_" + "a1" * 12,
        "LTAI" + "a1B2c3D4e5F6",
        "hf_" + "a" * 34,
    ],
)
def test_api_keys(key):
    assert hits(f"key={key}\n", "API_KEY") == [key]
    assert hits(f'"token": "{key}"', "API_KEY") == [key]


def test_api_key_negative():
    assert hits("sk-short", "API_KEY") == []
    assert hits("task-abcdefghijklmnopqrstuvwxyz0123", "API_KEY") == []  # 'sk-' inside a word
    assert hits("AKIA123", "API_KEY") == []


def test_private_key_block():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----"
    assert hits(f"x\n{pem}\ny", "PRIVATE_KEY") == [pem]
    assert hits("-----BEGIN PUBLIC KEY-----\nabc\n-----END PUBLIC KEY-----", "PRIVATE_KEY") == []
    # unterminated block: not matched (and must not hang)
    assert hits("-----BEGIN PRIVATE KEY-----\n" + "A" * 10000, "PRIVATE_KEY") == []


def test_jwt():
    t = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert hits(f"Authorization: {t}", "JWT") == [t]
    assert hits("eyJ.eyJ.x", "JWT") == []


def test_url_password_and_bearer():
    assert hits("postgres://admin:S3cretPw@db:5432/x", "SECRET") == ["S3cretPw"]
    assert hits("https://user@host/path", "SECRET") == []
    assert hits("Authorization: Bearer abcdefghijklmnop12345", "SECRET") == ["abcdefghijklmnop12345"]
    assert hits("the bearer of bad news", "SECRET") == []


@pytest.mark.parametrize(
    "text, secret",
    [
        ("password=hunter2hunter2", "hunter2hunter2"),
        ('PASSWORD = "p@ssw0rd!"', "p@ssw0rd!"),
        ("db_password: abc12345", "abc12345"),
        ("'api_key': 'abcd1234efgh'", "abcd1234efgh"),
        ('"client_secret":"abcd1234efgh"', "abcd1234efgh"),
        ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCY", None),  # contains '/', still one token
        ("密码：Abc12345", "Abc12345"),
        ("口令=Zz9988", "Zz9988"),
    ],
)
def test_secret_assignment_positive(text, secret):
    found = hits(text, "SECRET")
    assert len(found) == 1
    if secret:
        assert found == [secret]


@pytest.mark.parametrize(
    "text",
    [
        "password = new_password",
        "password = newPassword",
        "self.password = self.config.password",
        "token = DEFAULT_TOKEN",
        "api_key = os.environ['KEY']",
        "password = getpass()",
        "SECRET_KEY=${SECRET_KEY}",
        "password: ******",
        "token=None",
        "password: <your-password>",
        "password=short",  # < 6 chars
        "password: str",
        "def f(password: SecretStr)",
        # Default arguments are not secrets. The trailing bracket used to slip past
        # the None check, so "pwd=None):" was reported as the value (AGENTS.md K9).
        "def read(self, name, pwd=None):",
        "def __init__(self, host, port, token=None):",
        "x = dict(password=None)",
        # Backticks are how documentation writes these inline; the closing one must
        # not ride along and defeat the None check.
        "see `pwd=None` for the default",
    ],
)
def test_secret_assignment_negative(text):
    assert hits(text, "SECRET") == []


def test_a_real_password_inside_a_call_is_still_a_secret():
    assert hits("connect(password=hunter2hunter2)", "SECRET") == ["hunter2hunter2"]


# --- overlaps, options -----------------------------------------------------------------


def test_url_password_not_double_counted_with_assignment():
    out = labels("password=postgres://u:abcdef@h/x")
    assert [l for l, _ in out].count("SECRET") == 1


def test_email_wins_over_phone_inside_it():
    out = labels("13800138000@qq.com")
    assert out == [("EMAIL", "13800138000@qq.com")]


def test_only_skip_allow():
    t = "a@b.com 13800138000"
    assert labels(t, only=["PHONE"]) == [("PHONE", "13800138000")]
    assert labels(t, skip=["PHONE"]) == [("EMAIL", "a@b.com")]
    assert labels(t, allow=["a@b.com"]) == [("PHONE", "13800138000")]
    with pytest.raises(ValueError, match="unknown label"):
        Coatcheck(only=["PHONES"])


def test_allow_matches_normalized_form():
    assert labels("A@B.com", allow=["a@b.com"]) == []


def test_custom_rule():
    from coatcheck import Detector

    cc = Coatcheck(extra=[Detector.custom("EMPLOYEE_ID", r"\bE\d{6}\b")])
    assert cc.mask("badge E123456!") == "badge <EMPLOYEE_ID_1>!"
    with pytest.raises(ValueError):
        Detector.custom("employee", "x")
    with pytest.raises(ValueError):
        Detector.custom("A__B", "x")
    with pytest.raises(ValueError):
        Detector.custom("A_1", "x")


def test_empty_and_plain_text():
    cc = Coatcheck()
    assert cc.scan("") == []
    assert cc.mask("") == ""
    plain = "今天天气不错，我们 2024-05-01 开会，版本 v1.2.3，用时 12:30:45，共 1,234,567 元。"
    assert cc.scan(plain) == []
