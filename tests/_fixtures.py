"""Valid-by-construction test values.

Check digits are computed, never typed by hand, so a typo in a fixture cannot
make a test pass or fail for the wrong reason. All values are synthetic.
"""

from coatcheck.checksums import USCC_CHARSET, cn_id_check_char, luhn_ok, uscc_check_char


def make_id(prefix17: str = "11010519900307123") -> str:
    return prefix17 + cn_id_check_char(prefix17)


def make_uscc(prefix17: str = "91350100M000100Y4") -> str:
    return prefix17 + uscc_check_char(prefix17)


def luhn_complete(prefix: str) -> str:
    for c in "0123456789":
        if luhn_ok(prefix + c):
            return prefix + c
    raise AssertionError("unreachable")


VISA = luhn_complete("411111111111111")  # 16 digits
MASTERCARD = luhn_complete("555555555555444")
AMEX = luhn_complete("37828224631000")  # 15 digits
UNIONPAY16 = luhn_complete("622202000012345")
UNIONPAY19 = luhn_complete("622202000012345678")


def group4(s: str) -> str:
    return " ".join(s[i : i + 4] for i in range(0, len(s), 4))
