"""Built-in detectors.

A detector is a regex plus an optional validator. The validator sees the whole
text and the match, so it can check check digits and the surrounding context.
Each detector also has a priority: when two matches overlap, the higher
priority wins, then the longer one.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, List, Optional, Pattern

from .checksums import USCC_CHARSET, cn_id_ok, luhn_ok, uscc_ok

Validator = Callable[[str, "re.Match[str]"], bool]
Normalizer = Callable[[str], str]

# Digit-like entities must not touch other ASCII letters or digits. We do not
# use \w here because CJK characters are \w in Python and "手机13800138000"
# must still match.
_L = r"(?<![0-9A-Za-z])"
_R = r"(?![0-9A-Za-z])"


@dataclass(frozen=True)
class Detector:
    label: str
    pattern: Pattern[str]
    priority: int
    validator: Optional[Validator] = None
    group: int = 0
    normalizer: Optional[Normalizer] = None
    description: str = ""

    def finditer(self, text: str) -> Iterator["Finding"]:
        for m in self.pattern.finditer(text):
            if self.validator is not None and not self.validator(text, m):
                continue
            start, end = m.span(self.group)
            if start == end:
                continue
            value = text[start:end]
            yield Finding(self.label, start, end, value, self.priority, self.normalize(value))

    def normalize(self, value: str) -> str:
        return self.normalizer(value) if self.normalizer else value

    @classmethod
    def custom(cls, label: str, regex: str, *, priority: int = 55, flags: int = 0) -> "Detector":
        """Build a user-defined detector from a regular expression."""
        if not LABEL_RE.match(label):
            raise ValueError(
                f"invalid label {label!r}: use upper-case words joined by '_', e.g. EMPLOYEE_ID"
            )
        return cls(label, re.compile(regex, flags), priority, description="custom rule")


@dataclass(frozen=True)
class Finding:
    label: str
    start: int
    end: int
    value: str
    priority: int = 0
    key: str = ""  # normalized value; two findings with the same label+key share a placeholder


def _digits(s: str) -> str:
    return "".join(c for c in s if c.isdigit())


def _upper(s: str) -> str:
    return s.upper()


def _lower(s: str) -> str:
    return s.lower()


def _before(text: str, m: "re.Match[str]", n: int) -> str:
    return text[max(0, m.start() - n) : m.start()]


# --- Mainland China ----------------------------------------------------------

# 18-digit resident ID. Date and ISO 7064 check digit are verified.
CN_ID = Detector(
    "ID_CARD",
    re.compile(_L + r"[1-9]\d{5}(?:19|20)\d{2}\d{2}\d{2}\d{3}[\dXx]" + _R),
    priority=70,
    validator=lambda t, m: cn_id_ok(m.group()),
    normalizer=_upper,
    description="中国居民身份证号（18 位，校验出生日期与校验码） / PRC resident ID (18 digits, checksum)",
)


def _mobile_norm(s: str) -> str:
    d = _digits(s)
    if len(d) > 11 and d.startswith("0086"):
        d = d[4:]
    elif len(d) > 11 and d.startswith("86"):
        d = d[2:]
    return d


CN_MOBILE = Detector(
    "PHONE",
    re.compile(
        _L
        + r"(?:(?:\+|00)86[\s-]?)?1[3-9]\d(?:\d{8}|[\s-]\d{4}[\s-]\d{4})"
        + _R
    ),
    priority=50,
    normalizer=_mobile_norm,
    description="中国大陆手机号（可带 +86 与空格/横线） / PRC mobile number",
)

# Other countries: only when written with a leading "+", which keeps noise low.
def _intl_valid(text: str, m: "re.Match[str]") -> bool:
    v = m.group()
    digits = _digits(v)
    if not (8 <= len(digits) <= 15):
        return False
    # A single dot followed by one or two digits reads as a decimal point, so a
    # number literal such as the one this was written for is not a phone number.
    # Real international numbers group their digits in threes, so a lone dot with a
    # short tail only shows up in arithmetic.
    if v.count(".") == 1:
        tail = v.rsplit(".", 1)[1]
        if tail.isdigit() and len(tail) <= 2:
            return False
    return True


INTL_PHONE = Detector(
    "PHONE",
    re.compile(r"(?<![\w+])\+(?!86)[1-9]\d{0,2}(?:[\s.-]?\(?\d{1,4}\)?){2,5}" + _R),
    priority=48,
    validator=_intl_valid,
    normalizer=lambda s: "+" + _digits(s),
    description="国际电话号码（必须以 + 开头） / International number written with +",
)

CN_LANDLINE = Detector(
    "TEL",
    re.compile(
        _L
        + r"(?:(?:\((?:010|02\d|0[3-9]\d{2})\)\s?|(?:010|02\d|0[3-9]\d{2})[\s-])[2-9]\d{6,7}"
        + r"|[48]00(?:[\s-]\d{3}[\s-]?\d{4}|\d{3}[\s-]\d{4}))"
        + _R
    ),
    priority=45,
    normalizer=_digits,
    description="中国固定电话（区号需有分隔）与 400/800 号码 / PRC landline and 400/800",
)


def _uscc_valid(text: str, m: "re.Match[str]") -> bool:
    v = m.group()
    if not uscc_ok(v):
        return False
    if any(c.isalpha() for c in v):
        return True
    # An all-digit 18-char string passes the mod-31 check about 1 time in 31,
    # which is too noisy for logs full of numeric IDs. Require a keyword.
    ctx = _before(text, m, 24).lower()
    return any(k in ctx for k in ("信用代码", "社会信用", "税号", "纳税人识别号", "uscc", "credit code"))


CN_USCC = Detector(
    "USCC",
    re.compile(_L + "[" + USCC_CHARSET + "]{18}" + _R),
    priority=65,
    validator=_uscc_valid,
    normalizer=_upper,
    description="统一社会信用代码（GB 32100 校验） / Unified Social Credit Code",
)


def _card_valid(text: str, m: "re.Match[str]") -> bool:
    d = _digits(m.group())
    n = len(d)
    # Issuer ranges cut false positives from long numeric IDs (snowflake IDs
    # start with 1). Visa 4, Mastercard 51-55/22-27, Amex 34/37, JCB 35,
    # UnionPay/Discover 6.
    if d[0] == "4":
        ok_len = n in (13, 16, 19)
    elif d[:2] in ("34", "37"):
        ok_len = n == 15
    elif "51" <= d[:2] <= "55" or "2221" <= d[:4] <= "2720":
        ok_len = n == 16
    elif d[:2] == "35" or d[0] == "6":
        ok_len = 16 <= n <= 19
    else:
        return False
    return ok_len and luhn_ok(d)


BANK_CARD = Detector(
    "BANK_CARD",
    re.compile(
        _L
        + r"(?:\d{4}(?:[ -]\d{4}){2,3}(?:[ -]\d{1,3})?|\d{4}[ -]\d{6}[ -]\d{5}|\d{13,19})"
        + _R
    ),
    priority=60,
    validator=_card_valid,
    normalizer=_digits,
    description="银行卡/信用卡号（发卡行号段 + Luhn 校验） / Payment card (IIN + Luhn)",
)

_PROVINCES = "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼"
_PL = "A-HJ-NP-Z"  # plate letters exclude I and O

CN_PLATE = Detector(
    "PLATE",
    re.compile(
        "[" + _PROVINCES + "][" + _PL + r"][·• ]?"
        r"(?:[" + _PL + r"0-9]{5}[" + _PL + r"0-9]?|[" + _PL + r"0-9]{4}[挂学警港澳])"
        + _R
    ),
    priority=30,
    validator=lambda t, m: sum(c.isdigit() for c in m.group()) >= 3,
    normalizer=lambda s: re.sub(r"[·• ]", "", s),
    description="中国车牌（含新能源） / PRC licence plate",
)

# --- Generic personal data -----------------------------------------------------

EMAIL = Detector(
    "EMAIL",
    re.compile(
        r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@"
        r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,24}(?![A-Za-z0-9-])"
    ),
    priority=80,
    normalizer=_lower,
    description="电子邮箱 / Email address",
)

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"


# RFC 5737 reserves these three ranges for documentation and examples. They cannot
# route anywhere, so a hit there means the text is showing a placeholder address,
# not an endpoint that belongs to someone.
_DOC_IPV4_PREFIXES = ("192.0.2.", "198.51.100.", "203.0.113.")

# A word that turns the thing after it into a version or build number.
_VERSION_WORD = re.compile(
    r"(?i)(?:\b(?:version|ver|build|release|rev|revision|update|upgrade|patch|tag)\b|\bv)"
    r"\s*[:=#/]?\s*$"
)


def _ipv4_valid(text: str, m: "re.Match[str]") -> bool:
    v = m.group()
    if v in ("0.0.0.0", "255.255.255.255") or v.startswith("127."):
        return False
    s, e = m.start(), m.end()
    # "Chrome/120.0.0.0" is a version, not an address.
    if s >= 2 and text[s - 1] == "/" and text[s - 2].isalpha():
        return False
    if v.startswith(_DOC_IPV4_PREFIXES):
        return False
    # "1.2.3.4-release" and "v10.1.2.3" are the two other shapes a version takes.
    if text[e : e + 1] == "-" and text[e + 1 : e + 2].isalpha():
        return False
    # Only the tail of the prefix can hold a version word, and slicing the whole
    # prefix per match would be quadratic on a large file.
    if _VERSION_WORD.search(text[max(0, s - 32) : s]):
        return False
    return True


IPV4 = Detector(
    "IP",
    re.compile(r"(?<![0-9A-Za-z.])(?:" + _OCTET + r"\.){3}" + _OCTET + r"(?![0-9]|\.\d)"),
    priority=40,
    validator=_ipv4_valid,
    description="IPv4 地址（跳过 127.x、0.0.0.0 与版本号） / IPv4 address",
)


def _ipv6_valid(text: str, m: "re.Match[str]") -> bool:
    v = m.group()
    if v.count(":") < 2:
        return False
    try:
        addr = ipaddress.IPv6Address(v)
    except ValueError:
        return False
    return not (addr.is_loopback or addr.is_unspecified)


IPV6 = Detector(
    "IP",
    re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])"),
    priority=42,
    validator=_ipv6_valid,
    normalizer=lambda s: str(ipaddress.IPv6Address(s)),
    description="IPv6 地址 / IPv6 address",
)

# --- Credentials -------------------------------------------------------------

class _PemDetector(Detector):
    """PEM private key blocks, found in linear time.

    A single regex with a lazy body is quadratic on text that has many BEGIN
    lines and no END: every header rescans to the end of the input. Here, once
    an END marker is missing for a label, no later header with that label can
    have one either, so that label is dropped.
    """

    _BEGIN = re.compile(r"-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?)-----")

    def finditer(self, text: str) -> Iterator["Finding"]:
        resume = 0
        missing = set()
        for m in self._BEGIN.finditer(text):
            label = m.group(1)
            if m.start() < resume or label in missing:
                continue
            marker = f"-----END {label}-----"
            i = text.find(marker, m.end() + 1)
            if i == -1:
                missing.add(label)
                continue
            resume = i + len(marker)
            yield Finding(self.label, m.start(), resume, text[m.start() : resume], self.priority, text[m.start() : resume])


PRIVATE_KEY = _PemDetector(
    "PRIVATE_KEY",
    _PemDetector._BEGIN,
    priority=95,
    description="PEM 私钥块 / PEM private key block",
)

_API_KEY_RE = "|".join(
    [
        r"sk-ant-[A-Za-z0-9_-]{20,}",  # Anthropic
        r"sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}",  # OpenAI and compatible
        r"gh[pousr]_[A-Za-z0-9]{36,}",  # GitHub
        r"github_pat_[A-Za-z0-9_]{60,}",
        r"glpat-[A-Za-z0-9_-]{20,}",  # GitLab
        r"(?:AKIA|ASIA)[0-9A-Z]{16}",  # AWS access key id
        r"AIza[0-9A-Za-z_-]{35}",  # Google API key
        r"xox[abposr]-[A-Za-z0-9-]{10,}",  # Slack
        r"(?:sk|rk|pk)_(?:live|test)_[0-9A-Za-z]{20,}",  # Stripe
        r"LTAI[A-Za-z0-9]{12,24}",  # Alibaba Cloud AccessKey ID
        r"AKID[A-Za-z0-9]{32}",  # Tencent Cloud SecretId
        r"hf_[A-Za-z0-9]{30,}",  # Hugging Face
        r"npm_[A-Za-z0-9]{36}",  # npm
    ]
)

API_KEY = Detector(
    "API_KEY",
    re.compile(r"(?<![A-Za-z0-9_-])(?:" + _API_KEY_RE + r")(?![A-Za-z0-9_-])"),
    priority=90,
    description="常见云服务/大模型 API Key（OpenAI、Anthropic、GitHub、AWS、阿里云、腾讯云等） / Vendor API keys",
)

JWT = Detector(
    "JWT",
    re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    priority=88,
    description="JSON Web Token",
)

URL_PASSWORD = Detector(
    "SECRET",
    # The lookbehind starts a match only at the beginning of a run of scheme
    # characters, and the length cap bounds the scan. Without both, text like
    # "a.a.a.a." is quadratic: every letter after a dot is a possible start.
    re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]{0,30}://[^\s:/@]+:([^\s@/]+)@"),
    priority=85,
    group=1,
    description="URL 中的密码（如 postgres://user:pass@host） / Password inside a URL",
)

BEARER = Detector(
    "SECRET",
    re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{16,})"),
    priority=85,
    group=1,
    description="Authorization: Bearer 令牌 / Bearer token in an Authorization header",
)

_SECRET_KEYS = (
    r"pass(?:word|wd)?|pwd|secret|token|api[_-]?key|apikey|access[_-]?key"
    r"|private[_-]?key|client[_-]?secret|auth[_-]?token|credentials?"
)
_NOT_LITERAL = {
    "none", "null", "nil", "true", "false", "undefined", "required", "optional",
    "string", "str", "bytes", "secretstr", "changeme", "password", "xxxxxx",
    "******", "redacted", "hidden",
}


def _assign_valid(text: str, m: "re.Match[str]") -> bool:
    quoted = m.group(1) is not None
    v = m.group(2)
    # Trailing punctuation means the value stopped at a bracket or separator inside a
    # larger expression: "def read(self, name, pwd=None)" yields "None):". Compare the
    # bare word, or every "=None)" in a function signature reads as a password. The
    # backtick is here for the same reason: docs write `pwd=None` inline, and the
    # closing backtick would otherwise ride along and defeat the None check.
    core = v.rstrip(")]}:;,. \t\"'`")
    low = core.lower()
    if low in _NOT_LITERAL or set(core) <= set("*xX.-_"):
        return False
    if v.startswith(("$", "%", "{", "<", "[[")) or "(" in v or "${" in v:
        return False
    if not quoted:
        # Skip what is clearly code rather than a literal: attribute access
        # (self.password), indexing, snake_case or CONSTANT_CASE names without
        # digits (new_password, DEFAULT_PASS), and camelCase (newPassword).
        # A plain word or anything with a digit ("hunter2", "letmein") is kept:
        # in a .env file that is a real password, and for a privacy tool a
        # missed password costs more than a flagged variable.
        if "[" in v or re.fullmatch(r"[A-Za-z_]\w*(?:\.\w+)+", v):
            return False
        if not any(c.isdigit() for c in v):
            if re.fullmatch(r"[A-Za-z]+(?:_[A-Za-z]+)+", v) or re.fullmatch(r"[a-z]+(?:[A-Z][a-z]+)+", v):
                return False
    return True


SECRET_ASSIGNMENT = Detector(
    "SECRET",
    re.compile(
        # The prefix lets "db_password" and "AWS_SECRET_ACCESS_KEY" match. It
        # is bounded: an unbounded lazy prefix is quadratic on input like
        # "a.a.a.a." because every letter after a dot is a possible start.
        r"(?i)(?<![A-Za-z0-9])[A-Za-z0-9_.-]{0,40}?(?:" + _SECRET_KEYS + r")"
        r"[\"']?\s*(?::=|=>|[:=])\s*"
        # group 1: opening quote, if any. group 2: the value. A quoted value
        # runs to the closing quote; an unquoted one may not end on a closing
        # bracket, so "f(password: SecretStr)" yields SecretStr, not "SecretStr)".
        r"([\"'])?((?(1)[^\"'\s]{6,}|[^\s\"',;]{5,}[^\s\"',;)\]}]))"
    ),
    priority=75,
    group=2,
    validator=_assign_valid,
    description="赋值语句中的密码/令牌（password=..., api_key: ...） / Secrets in key=value assignments",
)

CN_PASSWORD = Detector(
    "SECRET",
    re.compile(r"(?:密码|口令|密钥)\s*[:：=]\s*([^\s，。,;；]{4,})"),
    priority=75,
    group=1,
    description="中文“密码：xxx”写法 / Chinese 'password: xxx'",
)


BUILTIN_DETECTORS: List[Detector] = [
    PRIVATE_KEY,
    API_KEY,
    JWT,
    URL_PASSWORD,
    BEARER,
    EMAIL,
    SECRET_ASSIGNMENT,
    CN_PASSWORD,
    CN_ID,
    CN_USCC,
    BANK_CARD,
    CN_MOBILE,
    INTL_PHONE,
    CN_LANDLINE,
    IPV6,
    IPV4,
    CN_PLATE,
]

# Upper-case words joined by single underscores. Each word starts with a letter
# so that "<LABEL>_<number>" can always be split unambiguously on restore.
LABEL_RE = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z][A-Z0-9]*)*\Z")


def all_labels(detectors: Iterable[Detector] = BUILTIN_DETECTORS) -> List[str]:
    seen: List[str] = []
    for d in detectors:
        if d.label not in seen:
            seen.append(d.label)
    return seen
