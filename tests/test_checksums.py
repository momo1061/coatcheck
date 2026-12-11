import pytest

from coatcheck.checksums import cn_id_ok, luhn_ok, uscc_ok
from tests._fixtures import AMEX, MASTERCARD, UNIONPAY19, VISA, luhn_complete, make_id, make_uscc


@pytest.mark.parametrize("n", [VISA, MASTERCARD, AMEX, UNIONPAY19, "79927398713"])
def test_luhn_accepts_valid(n):
    assert luhn_ok(n)


@pytest.mark.parametrize("n", ["", "7", "79927398710", "4111111111111112", "4111-1111", "４１１１"])
def test_luhn_rejects_invalid(n):
    assert not luhn_ok(n)


def test_luhn_changing_any_single_digit_breaks_it():
    for i in range(len(VISA)):
        for d in "0123456789":
            if d != VISA[i]:
                assert not luhn_ok(VISA[:i] + d + VISA[i + 1 :])


def test_known_public_sample_id():
    # 11010519491231002X is the sample number used in the GB 11643 literature.
    assert cn_id_ok("11010519491231002X")
    assert cn_id_ok("11010519491231002x")


def test_id_checksum_and_date():
    good = make_id()
    assert cn_id_ok(good)
    wrong = good[:-1] + ("0" if good[-1] != "0" else "1")
    assert not cn_id_ok(wrong)
    assert not cn_id_ok(make_id("11010519901307123"))  # month 13
    assert not cn_id_ok(make_id("11010519900230123"))  # 30 Feb
    assert not cn_id_ok(make_id("11010521990307123"))  # year 2199, in the future
    assert not cn_id_ok(good[:-1])  # 17 digits
    assert not cn_id_ok("")


def test_id_x_check_character():
    # find a prefix whose check character is X, to cover the 10 -> X branch
    for tail in range(1000):
        v = make_id("110105199003071" + f"{tail:02d}")
        if v.endswith("X"):
            assert cn_id_ok(v)
            return
    pytest.fail("no X case found")


def test_uscc():
    good = make_uscc()
    assert uscc_ok(good) and uscc_ok(good.lower())
    bad = good[:-1] + ("0" if good[-1] != "0" else "1")
    assert not uscc_ok(bad)
    assert not uscc_ok(good[:-1])
    assert not uscc_ok("9135010OM000100Y43")  # letter O is not in the charset


def test_luhn_complete_helper_is_consistent():
    assert luhn_ok(luhn_complete("123456"))
