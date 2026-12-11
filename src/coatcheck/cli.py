"""Command line interface: coatcheck mask | restore | scan | labels."""

from __future__ import annotations

import argparse
import codecs
import json
import os
import re
import sys
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from . import __version__
from .detectors import BUILTIN_DETECTORS, Detector
from .engine import BRACKETS, Coatcheck, line_col, redact
from .vault import Vault

EXIT_OK, EXIT_FOUND, EXIT_ERROR = 0, 1, 2

_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache"}

# --------------------------------------------------------------------------- #
# messages (zh / en)
# --------------------------------------------------------------------------- #

MSG: Dict[str, Dict[str, str]] = {
    "en": {
        "no_vault": "no vault given: pass --vault FILE or set COATCHECK_VAULT",
        "vault_missing": "vault file not found: {path}",
        "vault_bad": "cannot read vault {path}: {err}",
        "read_fail": "cannot read {path}: {err}",
        "not_utf8": "{path}: not valid UTF-8, skipped",
        "bad_rule": "bad --rule {rule!r}: {err}",
        "bad_label": "{err}",
        "masked": "masked {n} value(s) into {k} placeholder(s); vault: {path}",
        "restored": "restored {n} placeholder(s)",
        "unknown_ph": "note: {n} placeholder(s) not in the vault were left as they are: {ids}",
        "scan_none": "no sensitive data found in {n} file(s)",
        "scan_found": "{n} finding(s) in {f} file(s). Add '# coatcheck:ignore' to a line to accept it.",
        "vault_warn": "warning: the vault contains the original values in plain text; keep it private and out of git",
        "dir_none": "{path}: nothing to scan",
        "labels_head": "Built-in labels:",
        "unreadable_stdin": "stdin is not valid UTF-8",
    },
    "zh": {
        "no_vault": "未指定映射文件：请使用 --vault FILE，或设置环境变量 COATCHECK_VAULT",
        "vault_missing": "找不到映射文件：{path}",
        "vault_bad": "无法读取映射文件 {path}：{err}",
        "read_fail": "无法读取 {path}：{err}",
        "not_utf8": "{path}：不是有效的 UTF-8，已跳过",
        "bad_rule": "--rule {rule!r} 无效：{err}",
        "bad_label": "{err}",
        "masked": "已脱敏 {n} 处，共 {k} 个占位符；映射文件：{path}",
        "restored": "已还原 {n} 个占位符",
        "unknown_ph": "提示：有 {n} 个占位符不在映射文件中，已原样保留：{ids}",
        "scan_none": "在 {n} 个文件中未发现敏感信息",
        "scan_found": "在 {f} 个文件中发现 {n} 处敏感信息。若确认无需处理，可在该行加上 '# coatcheck:ignore'。",
        "vault_warn": "警告：映射文件以明文保存原始数据，请妥善保管，不要提交到 git",
        "dir_none": "{path}：没有可扫描的文件",
        "labels_head": "内置类型：",
        "unreadable_stdin": "标准输入不是有效的 UTF-8",
    },
}


def detect_lang(explicit: Optional[str] = None) -> str:
    if explicit in ("zh", "en"):
        return explicit
    for var in ("COATCHECK_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "")
        if v.lower().startswith("zh"):
            return "zh"
        if v:
            return "en"
    return "en"


class Cli:
    def __init__(self, lang: str) -> None:
        self.lang = lang

    def t(self, key: str, **kw: object) -> str:
        return MSG[self.lang][key].format(**kw)

    def err(self, key: str, **kw: object) -> None:
        print(f"coatcheck: {self.t(key, **kw)}", file=sys.stderr)

    def info(self, key: str, **kw: object) -> None:
        print(self.t(key, **kw), file=sys.stderr)


# --------------------------------------------------------------------------- #
# I/O helpers
# --------------------------------------------------------------------------- #


def _utf8_streams() -> None:
    for s in (sys.stderr, sys.stdout):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def read_text(cli: Cli, path: str) -> str:
    if path == "-":
        try:
            return sys.stdin.buffer.read().decode("utf-8")
        except UnicodeDecodeError:
            raise _Fail("unreadable_stdin")
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as exc:
        raise _Fail("read_fail", path=path, err=exc.strerror or exc)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _Fail("not_utf8", path=path)


def write_text(text: str, out: Optional[str]) -> None:
    data = text.encode("utf-8")
    if out in (None, "-"):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    else:
        with open(out, "wb") as f:
            f.write(data)


class _Fail(Exception):
    def __init__(self, key: str, **kw: object) -> None:
        super().__init__(key)
        self.key, self.kw = key, kw


def iter_files(paths: Sequence[str]) -> Iterator[Tuple[str, bool]]:
    """Yield (path, explicit). Directories are walked; hidden/vendor dirs skipped."""
    for p in paths:
        if p == "-":
            yield p, True
        elif os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
                for name in sorted(files):
                    yield os.path.join(root, name), False
        else:
            yield p, True


# --------------------------------------------------------------------------- #
# engine construction from CLI options
# --------------------------------------------------------------------------- #


def build_engine(args: argparse.Namespace, vault: Optional[Vault] = None) -> Coatcheck:
    extra: List[Detector] = []
    for rule in args.rule or []:
        name, sep, regex = rule.partition("=")
        if not sep or not regex:
            raise _Fail("bad_rule", rule=rule, err="expected NAME=REGEX")
        try:
            extra.append(Detector.custom(name.strip(), regex))
        except (re.error, ValueError) as exc:
            raise _Fail("bad_rule", rule=rule, err=exc)
    allow: List[str] = list(args.allow or [])
    if args.allow_file:
        allow += [ln.strip() for ln in read_text(args.cli, args.allow_file).splitlines() if ln.strip() and not ln.startswith("#")]
    try:
        return Coatcheck(
            only=args.only.split(",") if args.only else None,
            skip=args.skip.split(",") if args.skip else (),
            extra=extra,
            allow=allow,
            brackets=BRACKETS[getattr(args, "brackets", "angle")],
            merge_variants=getattr(args, "merge_variants", False),
            vault=vault,
        )
    except ValueError as exc:
        raise _Fail("bad_label", err=exc)


def load_vault(cli: Cli, path: Optional[str], must_exist: bool) -> Vault:
    path = path or os.environ.get("COATCHECK_VAULT")
    if not path:
        raise _Fail("no_vault")
    if not os.path.exists(path):
        if must_exist:
            raise _Fail("vault_missing", path=path)
        return Vault()
    try:
        return Vault.load(path)
    except (OSError, ValueError) as exc:
        raise _Fail("vault_bad", path=path, err=exc)


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def cmd_mask(args: argparse.Namespace) -> int:
    cli: Cli = args.cli
    vault_path = args.vault or os.environ.get("COATCHECK_VAULT")
    vault = load_vault(cli, vault_path, must_exist=False)
    before = len(vault)
    cc = build_engine(args, vault)
    text = read_text(cli, args.file)
    n = len(cc.scan(text))
    masked = cc.mask(text)
    assert vault_path
    vault.save(vault_path)  # save first: output without a vault cannot be undone
    write_text(masked, args.output)
    if not args.quiet:
        cli.info("masked", n=n, k=len(vault) - before, path=vault_path)
        if before == 0 and len(vault):
            cli.info("vault_warn")
    return EXIT_OK


_ANY_PLACEHOLDER = {
    name: re.compile(re.escape(o) + r"\s*([A-Za-z][A-Za-z0-9_]*_\d+)\s*" + re.escape(c))
    for name, (o, c) in BRACKETS.items()
}


def cmd_restore(args: argparse.Namespace) -> int:
    cli: Cli = args.cli
    vault = load_vault(cli, args.vault, must_exist=True)
    cc = build_engine(args, vault)
    if args.file == "-" and args.output in (None, "-"):
        # Pipe mode: restore while the model is still talking.
        dec = codecs.getincrementaldecoder("utf-8")(errors="strict")
        sr = cc.stream_restorer()
        read = getattr(sys.stdin.buffer, "read1", sys.stdin.buffer.read)
        try:
            while True:
                chunk = read(8192)
                if not chunk:
                    break
                out = sr.feed(dec.decode(chunk))
                if out:
                    sys.stdout.buffer.write(out.encode("utf-8"))
                    sys.stdout.buffer.flush()
            tail = sr.flush() + ""
            dec.decode(b"", final=True)
        except UnicodeDecodeError:
            raise _Fail("unreadable_stdin")
        if tail:
            sys.stdout.buffer.write(tail.encode("utf-8"))
            sys.stdout.buffer.flush()
        return EXIT_OK
    text = read_text(cli, args.file)
    restored = cc.restore(text)
    write_text(restored, args.output)
    if not args.quiet:
        known = len(_ANY_PLACEHOLDER[args.brackets].findall(text))
        unknown = sorted({m.upper() for m in _ANY_PLACEHOLDER[args.brackets].findall(restored)})
        cli.info("restored", n=known - len(unknown) if known >= len(unknown) else 0)
        if unknown:
            shown = ", ".join(unknown[:5]) + (" …" if len(unknown) > 5 else "")
            cli.info("unknown_ph", n=len(unknown), ids=shown)
    return EXIT_OK


def cmd_scan(args: argparse.Namespace) -> int:
    cli: Cli = args.cli
    cc = build_engine(args)
    rows: List[dict] = []
    files = 0
    for path, explicit in iter_files(args.paths):
        try:
            text = read_text(cli, path)
        except _Fail as exc:
            if explicit or exc.key != "not_utf8":
                cli.err(exc.key, **exc.kw)
                if explicit and exc.key != "not_utf8":
                    return EXIT_ERROR
            continue
        files += 1
        findings = cc.scan(text, honor_ignore=True)
        for f, (ln, col) in zip(findings, line_col(text, [f.start for f in findings])):
            rows.append({"path": "<stdin>" if path == "-" else path, "line": ln, "col": col, "label": f.label, "match": redact(f)})
    if args.format == "json":
        json.dump(rows, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        for r in rows:
            print(f"{r['path']}:{r['line']}:{r['col']}: {r['label']} {r['match']}")
    if not args.quiet and args.format == "text":
        if rows:
            cli.info("scan_found", n=len(rows), f=len({r["path"] for r in rows}))
        else:
            cli.info("scan_none", n=files)
    return EXIT_FOUND if rows else EXIT_OK


def cmd_labels(args: argparse.Namespace) -> int:
    cli: Cli = args.cli
    seen: Dict[str, List[str]] = {}
    for d in BUILTIN_DETECTORS:
        seen.setdefault(d.label, [])
        if d.description:
            seen[d.label].append(d.description.split(" / ")[0 if cli.lang == "zh" else -1])
    print(cli.t("labels_head"))
    for label, descs in seen.items():
        print(f"  {label:<12} {'; '.join(descs)}")
    return EXIT_OK


# --------------------------------------------------------------------------- #
# argument parsing
# --------------------------------------------------------------------------- #

HELP = {
    "en": {
        "desc": "Mask sensitive data with placeholders before sending text to an LLM, and restore it afterwards.",
        "mask": "replace sensitive values with placeholders and save the mapping to a vault file",
        "restore": "put the original values back using the vault file",
        "scan": "report sensitive values without changing anything (exit 1 if found; for CI and pre-commit)",
        "labels": "list the built-in entity types",
        "file": "input file, or - for stdin (default: -)",
        "paths": "files or directories to scan, or - for stdin",
        "vault": "vault file (or set COATCHECK_VAULT); an existing vault is extended",
        "output": "write result to this file instead of stdout",
        "only": "only detect these labels, comma-separated (e.g. PHONE,EMAIL)",
        "skip": "do not detect these labels, comma-separated",
        "allow": "never treat this exact value as sensitive (repeatable)",
        "allow_file": "file with one allowed value per line",
        "rule": "extra rule NAME=REGEX, e.g. EMPLOYEE_ID='E\\d{6}' (repeatable)",
        "brackets": "placeholder style: angle <X_1>, square [X_1], brace {X_1}, double {{X_1}}",
        "merge": "give case/format variants of one value (same email in other case, phone with or without spaces) one placeholder; restore then returns the first form seen",
        "quiet": "no summary on stderr",
        "format": "output format",
        "lang": "message language (default: from LANG)",
    },
    "zh": {
        "desc": "把文本发给大模型前，用占位符替换敏感信息；拿到回复后再还原。",
        "mask": "用占位符替换敏感信息，并把映射保存到 vault 文件",
        "restore": "根据 vault 文件把原始内容还原回来",
        "scan": "只检查、不修改（发现敏感信息时退出码为 1，适合 CI 与 pre-commit）",
        "labels": "列出内置的识别类型",
        "file": "输入文件，- 表示标准输入（默认 -）",
        "paths": "要扫描的文件或目录，- 表示标准输入",
        "vault": "映射文件（或设置 COATCHECK_VAULT）；文件已存在时会在其基础上追加",
        "output": "把结果写入该文件，而不是标准输出",
        "only": "只识别这些类型，逗号分隔（如 PHONE,EMAIL）",
        "skip": "不识别这些类型，逗号分隔",
        "allow": "该值不视为敏感信息（可重复）",
        "allow_file": "白名单文件，每行一个值",
        "rule": "自定义规则 NAME=正则，如 EMPLOYEE_ID='E\\d{6}'（可重复）",
        "brackets": "占位符样式：angle <X_1>、square [X_1]、brace {X_1}、double {{X_1}}",
        "merge": "同一实体的不同写法（大小写不同的邮箱、带/不带空格的手机号）共用一个占位符；还原时使用最先出现的写法",
        "quiet": "不在 stderr 输出统计信息",
        "format": "输出格式",
        "lang": "提示语言（默认根据 LANG 判断）",
    },
}


def build_parser(lang: str) -> argparse.ArgumentParser:
    h = HELP[lang]
    p = argparse.ArgumentParser(prog="coatcheck", description=h["desc"])
    p.add_argument("--version", action="version", version=f"coatcheck {__version__}")
    p.add_argument("--lang", choices=("zh", "en"), help=h["lang"])
    sub = p.add_subparsers(dest="command", metavar="{mask,restore,scan,labels}")
    sub.required = True

    def common(sp: argparse.ArgumentParser, *, detect: bool = True) -> None:
        sp.add_argument("-q", "--quiet", action="store_true", help=h["quiet"])
        if detect:
            sp.add_argument("--only", help=h["only"])
            sp.add_argument("--skip", help=h["skip"])
            sp.add_argument("--allow", action="append", metavar="VALUE", help=h["allow"])
            sp.add_argument("--allow-file", metavar="FILE", help=h["allow_file"])
            sp.add_argument("--rule", action="append", metavar="NAME=REGEX", help=h["rule"])

    sp = sub.add_parser("mask", help=h["mask"], description=h["mask"])
    sp.add_argument("file", nargs="?", default="-", help=h["file"])
    sp.add_argument("-V", "--vault", metavar="FILE", help=h["vault"])
    sp.add_argument("-o", "--output", metavar="FILE", help=h["output"])
    sp.add_argument("--brackets", choices=sorted(BRACKETS), default="angle", help=h["brackets"])
    sp.add_argument("--merge-variants", action="store_true", help=h["merge"])
    common(sp)
    sp.set_defaults(func=cmd_mask)

    sp = sub.add_parser("restore", help=h["restore"], description=h["restore"])
    sp.add_argument("file", nargs="?", default="-", help=h["file"])
    sp.add_argument("-V", "--vault", metavar="FILE", help=h["vault"])
    sp.add_argument("-o", "--output", metavar="FILE", help=h["output"])
    sp.add_argument("--brackets", choices=sorted(BRACKETS), default="angle", help=h["brackets"])
    sp.set_defaults(only=None, skip=None, allow=None, allow_file=None, rule=None)
    common(sp, detect=False)
    sp.set_defaults(func=cmd_restore)

    sp = sub.add_parser("scan", help=h["scan"], description=h["scan"])
    sp.add_argument("paths", nargs="*", default=["-"], help=h["paths"])
    sp.add_argument("--format", choices=("text", "json"), default="text", help=h["format"])
    common(sp)
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("labels", help=h["labels"], description=h["labels"])
    sp.set_defaults(func=cmd_labels)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _utf8_streams()
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=("zh", "en"))
    known, _ = pre.parse_known_args(argv)
    lang = detect_lang(known.lang)
    args = build_parser(lang).parse_args(argv)
    cli = Cli(lang)
    args.cli = cli
    try:
        return args.func(args)
    except _Fail as exc:
        cli.err(exc.key, **exc.kw)
        return EXIT_ERROR
    except BrokenPipeError:
        return EXIT_OK
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
