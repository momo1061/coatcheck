"""Command line interface: coatcheck mask | restore | scan | labels."""

from __future__ import annotations

import argparse
import codecs
import fnmatch
import hashlib
import json
import os
import re
import sys
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

from . import __version__
from .detectors import BUILTIN_DETECTORS, Detector, Finding
from .engine import BRACKETS, Coatcheck, line_col, redact
from .structured import mask_csv, mask_json, mask_lines, restore_csv, restore_json, restore_lines
from .vault import Vault, VaultConflict

EXIT_OK, EXIT_FOUND, EXIT_ERROR = 0, 1, 2
BASELINE_VERSION = 1

# Directories that never hold source you meant to scan. Glob patterns are allowed so
# per-package output like "coatcheck.egg-info" is covered without listing each name.
_SKIP_DIR_GLOBS = (
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".eggs",
    "*.egg-info",
    "*.dist-info",
)


def _is_vendor_dir(name: str) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _SKIP_DIR_GLOBS)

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
        "binary_file": "{path}: looks like a binary file, not text",
        "unreadable_skipped": "{n} file(s) could not be read as UTF-8 and were NOT scanned: {examples}. Pass --skip-unreadable to accept this, or convert them first.",
        "bad_rule": "bad --rule {rule!r}: {err}",
        "bad_label": "{err}",
        "masked": "masked {n} value(s) into {k} placeholder(s); vault: {path}",
        "restored": "restored {n} placeholder(s)",
        "unknown_ph": "note: {n} placeholder(s) not in the vault were left as they are: {ids}",
        "scan_none": "no sensitive data found in {n} file(s)",
        "scan_found": "{n} finding(s) in {f} file(s). Add '# coatcheck:ignore' to a line to accept it.",
        "baseline_written": "baseline written: {n} finding(s) into {path}",
        "baseline_missing": "baseline file not found: {path} (create it with --update-baseline)",
        "baseline_bad": "cannot read baseline {path}: {err}",
        "baseline_summary": "{known} finding(s) already in the baseline, {new} new",
        "need_baseline": "--update-baseline needs --baseline FILE",
        "structured_bad": "cannot treat the input as {fmt}: {err}",
        "vault_warn": "warning: the vault contains the original values in plain text; keep it private and out of git",
        "vault_conflict": "the vault {path} changed while this command was running, so nothing was written. Re-run the command so it reads the latest vault.",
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
        "binary_file": "{path}：看起来是二进制文件，不是文本",
        "unreadable_skipped": "有 {n} 个文件无法按 UTF-8 读取，**没有**被扫描：{examples}。若要接受这一点，请加 --skip-unreadable；或先把它们转成 UTF-8。",
        "bad_rule": "--rule {rule!r} 无效：{err}",
        "bad_label": "{err}",
        "masked": "已脱敏 {n} 处，共 {k} 个占位符；映射文件：{path}",
        "restored": "已还原 {n} 个占位符",
        "unknown_ph": "提示：有 {n} 个占位符不在映射文件中，已原样保留：{ids}",
        "scan_none": "在 {n} 个文件中未发现敏感信息",
        "scan_found": "在 {f} 个文件中发现 {n} 处敏感信息。若确认无需处理，可在该行加上 '# coatcheck:ignore'。",
        "baseline_written": "已写入基线：{n} 处敏感信息 -> {path}",
        "baseline_missing": "找不到基线文件：{path}（用 --update-baseline 生成）",
        "baseline_bad": "无法读取基线文件 {path}：{err}",
        "baseline_summary": "基线中已有 {known} 处，新增 {new} 处",
        "need_baseline": "--update-baseline 需要同时给出 --baseline FILE",
        "structured_bad": "无法把输入当作 {fmt} 处理：{err}",
        "vault_warn": "警告：映射文件以明文保存原始数据，请妥善保管，不要提交到 git",
        "vault_conflict": "映射文件 {path} 在本次命令运行期间被改动了，因此没有写入任何内容。请重新运行，让它读到最新的映射。",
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
        # getattr rather than s.reconfigure: the declared type of sys.stdout is
        # TextIO, which has no reconfigure, and a null type: ignore would rot. This
        # also covers swapped-in streams (StringIO in tests) that lack the method.
        reconfigure = getattr(s, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _looks_binary(data: bytes) -> bool:
    """A NUL byte means binary rather than text, for practical purposes.

    Cheap and good enough. It also classifies UTF-16 text as binary, which is the
    same outcome that code had before (it failed to decode and was skipped); the
    case that matters here is a GBK or Latin-1 file, which has no NULs and is now
    reported instead of vanishing.
    """
    return b"\x00" in data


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
    if _looks_binary(data):
        raise _Fail("binary_file", path=path)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _Fail("not_utf8", path=path)


def _has_bom(path: str) -> bool:
    """True if a named input file starts with a UTF-8 BOM.

    read_text decodes with utf-8-sig, which strips the BOM. mask and restore have
    to put it back on output, or a BOM-bearing file cannot round-trip byte for byte
    (AGENTS.md K2). Windows editors write this BOM by default, so it is the common
    case there rather than an exotic one. Stdin is decoded as plain utf-8, so a BOM
    arriving through a pipe stays in the text and needs no special handling.
    """
    if path == "-":
        return False
    try:
        with open(path, "rb") as f:
            return f.read(len(codecs.BOM_UTF8)) == codecs.BOM_UTF8
    except OSError:
        return False


def write_text(text: str, out: Optional[str], bom: bool = False) -> None:
    data = text.encode("utf-8")
    if bom:
        data = codecs.BOM_UTF8 + data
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


def _norm(path: str) -> str:
    """Forward slashes, so ignore patterns mean the same thing on every platform."""
    return path.replace(os.sep, "/")


def _is_excluded(rel: str, name: str, patterns: Sequence[str]) -> bool:
    """True if a path, or its basename, matches any exclude glob.

    Matching is case-sensitive on purpose, so a pattern means the same thing on
    Windows and Linux. A pattern without wildcards also matches anything *under*
    that name, so ``--exclude tests`` skips the whole tests/ tree.
    """
    rel = _norm(rel)
    for pat in patterns:
        pat = _norm(pat)
        if fnmatch.fnmatchcase(rel, pat) or fnmatch.fnmatchcase(name, pat):
            return True
        if rel.startswith(pat.rstrip("/") + "/"):
            return True
    return False


def iter_files(paths: Sequence[str], exclude: Sequence[str] = ()) -> Iterator[Tuple[str, bool]]:
    """Yield (path, explicit). Directories are walked; vendor dirs and excluded paths skipped."""
    for p in paths:
        if p == "-":
            yield p, True
        elif os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                rel_root = os.path.relpath(root, p)
                if rel_root == os.curdir:
                    rel_root = ""
                dirs[:] = sorted(
                    d
                    for d in dirs
                    if not _is_vendor_dir(d)
                    and not _is_excluded(os.path.join(rel_root, d) if rel_root else d, d, exclude)
                )
                for name in sorted(files):
                    rel = os.path.join(rel_root, name) if rel_root else name
                    if _is_excluded(rel, name, exclude):
                        continue
                    yield os.path.join(root, name), False
        elif not _is_excluded(p, os.path.basename(p), exclude):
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
        vault = Vault()
        # Remember that there was no file here, so that a second process creating it
        # first is caught instead of silently overwritten.
        vault.track(path)
        return vault
    try:
        return Vault.load(path)
    except (OSError, ValueError) as exc:
        raise _Fail("vault_bad", path=path, err=exc)


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def _apply_mask(cc: Coatcheck, text: str, fmt: str, mask_keys: bool) -> str:
    try:
        if fmt == "json":
            return mask_json(text, cc, mask_keys=mask_keys)
        if fmt == "csv":
            return mask_csv(text, cc)
        if fmt == "lines":
            return mask_lines(text, cc)
    except ValueError as exc:
        raise _Fail("structured_bad", fmt=fmt, err=exc)
    return cc.mask(text)


def _apply_restore(cc: Coatcheck, text: str, fmt: str) -> str:
    try:
        if fmt == "json":
            return restore_json(text, cc)
        if fmt == "csv":
            return restore_csv(text, cc)
        if fmt == "lines":
            return restore_lines(text, cc)
    except ValueError as exc:
        raise _Fail("structured_bad", fmt=fmt, err=exc)
    return cc.restore(text)


def cmd_mask(args: argparse.Namespace) -> int:
    cli: Cli = args.cli
    vault_path = args.vault or os.environ.get("COATCHECK_VAULT")
    vault = load_vault(cli, vault_path, must_exist=False)
    before = len(vault)
    cc = build_engine(args, vault)
    text = read_text(cli, args.file)
    n = len(cc.scan(text))
    masked = _apply_mask(cc, text, args.as_format, args.mask_keys)
    assert vault_path
    vault.save(vault_path)  # save first: output without a vault cannot be undone
    write_text(masked, args.output, _has_bom(args.file))
    if not args.quiet:
        cli.info("masked", n=n, k=len(vault) - before, path=vault_path)
        if before == 0 and len(vault):
            cli.info("vault_warn")
    return EXIT_OK


_ANY_PLACEHOLDER = {
    name: re.compile(re.escape(o) + r"\s*([A-Za-z][A-Za-z0-9_]*_\d+)\s*" + re.escape(c))
    for name, (o, c) in BRACKETS.items()
}


def _stable_path(path: str) -> str:
    """Path for a baseline id: relative to the cwd when possible, absolute otherwise.

    os.path.relpath raises ValueError on Windows when the target and the cwd sit on
    different drives, which happens as soon as you scan a temp directory from a repo
    on another drive. Prefer the relative form because it survives moving the tree
    between machines; fall back rather than crashing the scan.
    """
    try:
        return _norm(os.path.relpath(path))
    except ValueError:
        return _norm(os.path.abspath(path))


def _baseline_id(path: str, f: Finding) -> str:
    """A stable handle for one finding, safe to write into a committed file.

    The value itself is never stored: it is the sensitive thing, and a baseline is
    meant to be checked in. A hash of the normalized value is enough to recognize
    the same secret on the next run and cannot be turned back into the original.
    The line number is deliberately not part of the id, because it drifts whenever
    anyone edits the file above the finding.

    Fields are joined with '|' rather than a colon on purpose: joining them with
    colons makes a line that reads like a key/value assignment, which the secret
    detector flags, and then the baseline reports its own contents.
    """
    key = f.key or f.value
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"{_stable_path(path)}|{f.label}|{digest}"


def _load_baseline(cli: Cli, path: str) -> Set[str]:
    if not os.path.exists(path):
        raise _Fail("baseline_missing", path=path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise _Fail("baseline_bad", path=path, err=exc)
    if not isinstance(data, dict) or data.get("coatcheck_baseline") != BASELINE_VERSION:
        raise _Fail("baseline_bad", path=path, err="not a coatcheck baseline")
    ids = data.get("findings")
    if not isinstance(ids, list):
        raise _Fail("baseline_bad", path=path, err="missing 'findings' list")
    return {str(i) for i in ids}


def _save_baseline(path: str, ids: Sequence[str]) -> None:
    payload = {"coatcheck_baseline": BASELINE_VERSION, "findings": sorted(set(ids))}
    # LF everywhere: the file is committed, and .gitattributes normalizes to LF, so
    # writing CRLF on Windows would leave the tree permanently dirty after each run.
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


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
    restored = _apply_restore(cc, text, args.as_format)
    write_text(restored, args.output, _has_bom(args.file))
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
    if args.update_baseline and not args.baseline:
        raise _Fail("need_baseline")
    cc = build_engine(args)
    exclude: List[str] = list(args.exclude or [])
    if args.ignore_file:
        for line in read_text(cli, args.ignore_file).splitlines():
            entry = line.strip()
            if entry and not entry.startswith("#"):
                exclude.append(entry)

    rows: List[Dict[str, Any]] = []
    files = 0
    unreadable: List[str] = []
    # The baseline file is bookkeeping, not source: never scan it, or it reports
    # its own contents back at you.
    skip_abs = os.path.abspath(args.baseline) if args.baseline else None
    for path, explicit in iter_files(args.paths, exclude):
        if skip_abs is not None and path != "-" and os.path.abspath(path) == skip_abs:
            continue
        try:
            text = read_text(cli, path)
        except _Fail as exc:
            if exc.key == "binary_file":
                # A binary file found while walking a tree is simply not text we can
                # check. Naming one explicitly is a user mistake worth reporting.
                if explicit:
                    cli.err(exc.key, **exc.kw)
                    return EXIT_ERROR
                continue
            if exc.key == "not_utf8":
                # Text we could not decode. Silently skipping it would let a whole
                # GBK directory pass as "clean", which is the K1 bug.
                unreadable.append(path)
                if explicit:
                    cli.err(exc.key, **exc.kw)
                continue
            cli.err(exc.key, **exc.kw)
            if explicit:
                return EXIT_ERROR
            continue
        files += 1
        findings = cc.scan(text, honor_ignore=True)
        for f, (ln, col) in zip(findings, line_col(text, [f.start for f in findings])):
            rows.append(
                {
                    "path": "<stdin>" if path == "-" else path,
                    "line": ln,
                    "col": col,
                    "label": f.label,
                    "match": redact(f),
                    # Stdin has no stable identity across runs, so it never matches a baseline.
                    "id": None if path == "-" else _baseline_id(path, f),
                }
            )

    known: Optional[Set[str]] = None
    if args.baseline:
        if args.update_baseline:
            _save_baseline(args.baseline, [r["id"] for r in rows if r["id"]])
            if not args.quiet:
                cli.info("baseline_written", n=len(rows), path=args.baseline)
            return EXIT_OK
        known = _load_baseline(cli, args.baseline)

    shown = rows if known is None else [r for r in rows if r["id"] is None or r["id"] not in known]

    if args.format == "json":
        json.dump(shown, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        for r in shown:
            print(f"{r['path']}:{r['line']}:{r['col']}: {r['label']} {r['match']}")
    if not args.quiet and args.format == "text":
        if known is not None:
            cli.info("baseline_summary", known=len(rows) - len(shown), new=len(shown))
        elif shown:
            cli.info("scan_found", n=len(shown), f=len({r["path"] for r in shown}))
        elif not unreadable:
            # Saying "nothing found" while some files were never opened is the exact
            # misleading report K1 was about, so stay quiet and let the warning below
            # be the last word.
            cli.info("scan_none", n=files)
    if unreadable:
        # Not gated on --quiet: this one changes what the exit code means, so hiding
        # it would be exactly the silent pass that K1 was about.
        examples = ", ".join(unreadable[:3]) + (", ..." if len(unreadable) > 3 else "")
        cli.err("unreadable_skipped", n=len(unreadable), examples=examples)
        if not args.skip_unreadable:
            return EXIT_ERROR
    return EXIT_FOUND if shown else EXIT_OK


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
        "exclude": "skip paths matching this glob, case-sensitive (repeatable, e.g. tests or *.md)",
        "ignore_file": "file with one exclude glob per line (# starts a comment)",
        "baseline": "ignore findings already listed in this baseline file; only new ones fail",
        "update_baseline": "rewrite the baseline file from the current findings and exit 0",
        "skip_unreadable": "do not fail when files are not UTF-8; they are still reported as not scanned",
        "as_format": "read the input as: text (default), json, csv, or lines (one record per line, for logs)",
        "mask_keys": "with --as json, mask object keys as well as values",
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
        "exclude": "跳过匹配该通配符的路径，区分大小写（可重复，如 tests 或 *.md）",
        "ignore_file": "忽略文件，每行一个排除通配符（# 开头为注释）",
        "baseline": "忽略基线文件中已登记的命中，只有新增的才导致失败",
        "update_baseline": "用当前命中重写基线文件，并正常退出",
        "skip_unreadable": "文件不是 UTF-8 时不算失败（仍会提示这些文件没有被扫描）",
        "as_format": "按什么格式读输入：text（默认）、json、csv、lines（每行一条记录，用于日志）",
        "mask_keys": "配合 --as json 使用：连对象的键名一起脱敏",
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
    sp.add_argument("--as", dest="as_format", choices=("text", "json", "csv", "lines"), default="text", help=h["as_format"])
    sp.add_argument("--mask-keys", action="store_true", help=h["mask_keys"])
    sp.add_argument("--brackets", choices=sorted(BRACKETS), default="angle", help=h["brackets"])
    sp.add_argument("--merge-variants", action="store_true", help=h["merge"])
    common(sp)
    sp.set_defaults(func=cmd_mask)

    sp = sub.add_parser("restore", help=h["restore"], description=h["restore"])
    sp.add_argument("file", nargs="?", default="-", help=h["file"])
    sp.add_argument("-V", "--vault", metavar="FILE", help=h["vault"])
    sp.add_argument("-o", "--output", metavar="FILE", help=h["output"])
    sp.add_argument("--as", dest="as_format", choices=("text", "json", "csv", "lines"), default="text", help=h["as_format"])
    sp.add_argument("--brackets", choices=sorted(BRACKETS), default="angle", help=h["brackets"])
    sp.set_defaults(only=None, skip=None, allow=None, allow_file=None, rule=None, mask_keys=False)
    common(sp, detect=False)
    sp.set_defaults(func=cmd_restore)

    sp = sub.add_parser("scan", help=h["scan"], description=h["scan"])
    sp.add_argument("paths", nargs="*", default=["-"], help=h["paths"])
    sp.add_argument("--format", choices=("text", "json"), default="text", help=h["format"])
    sp.add_argument("--exclude", action="append", metavar="GLOB", help=h["exclude"])
    sp.add_argument("--ignore-file", metavar="FILE", help=h["ignore_file"])
    sp.add_argument("--baseline", metavar="FILE", help=h["baseline"])
    sp.add_argument("--update-baseline", action="store_true", help=h["update_baseline"])
    sp.add_argument("--skip-unreadable", action="store_true", help=h["skip_unreadable"])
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
    func: Callable[[argparse.Namespace], int] = args.func
    try:
        return func(args)
    except _Fail as exc:
        cli.err(exc.key, **exc.kw)
        return EXIT_ERROR
    except VaultConflict as exc:
        cli.err("vault_conflict", path=exc.path)
        return EXIT_ERROR
    except BrokenPipeError:
        return EXIT_OK
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
