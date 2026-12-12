"""CLI behaviour, run in-process and as a real subprocess."""

import io
import json
import os
import subprocess
import sys
import time

import pytest

from coatcheck import Coatcheck
from coatcheck.cli import main
from tests._fixtures import VISA, make_id

SRC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")


def run(args, stdin=b"", cwd=None):
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="utf-8")
    env.pop("COATCHECK_VAULT", None)
    return subprocess.run(
        [sys.executable, "-m", "coatcheck", *args], input=stdin, capture_output=True, cwd=cwd, env=env, timeout=30
    )


def test_mask_then_restore_via_files(tmp_path):
    # Write and compare raw bytes throughout. Path.write_text/read_text translate
    # newlines on Windows, so a "\n" input would become "\r\n" and the text round-trip
    # assertion below would fail even though the tool is behaving correctly.
    src = tmp_path / "in.txt"
    src.write_bytes("联系 13800138000 或 a@b.com\n".encode("utf-8"))
    masked = tmp_path / "m.txt"
    back = tmp_path / "back.txt"
    v = str(tmp_path / "v.json")
    r = run(["--lang", "en", "mask", str(src), "-V", v, "-o", str(masked)])
    assert r.returncode == 0, r.stderr
    assert masked.read_bytes() == "联系 <PHONE_1> 或 <EMAIL_1>\n".encode("utf-8")
    assert b"masked 2 value(s) into 2 placeholder(s)" in r.stderr
    r = run(["restore", str(masked), "-V", v])
    assert r.returncode == 0
    # Byte-exact round-trip is the tool's core promise, so assert on bytes: this
    # holds on every platform and does not silently pass via newline translation.
    assert r.stdout == src.read_bytes()
    r = run(["restore", str(masked), "-V", v, "-o", str(back)])
    assert r.returncode == 0
    assert back.read_bytes() == src.read_bytes()


def test_pipe_roundtrip_and_vault_env_var(tmp_path):
    v = str(tmp_path / "v.json")
    env_vault = {"COATCHECK_VAULT": v}
    env = dict(os.environ, PYTHONPATH=SRC, **env_vault)
    m = subprocess.run([sys.executable, "-m", "coatcheck", "mask", "-q"], input="x 13800138000".encode(), capture_output=True, env=env)
    assert m.stdout == b"x <PHONE_1>"
    r = subprocess.run([sys.executable, "-m", "coatcheck", "restore"], input=m.stdout, capture_output=True, env=env)
    assert r.stdout == b"x 13800138000"


def test_mask_extends_existing_vault(tmp_path):
    v = str(tmp_path / "v.json")
    run(["mask", "-q", "-V", v], b"13800138000")
    r = run(["mask", "-q", "-V", v], b"13900139000 13800138000")
    assert r.stdout == b"<PHONE_2> <PHONE_1>"


def test_utf8_bom_and_crlf_preserved(tmp_path):
    # Windows editors routinely save UTF-8 with a BOM. Decoding strips it, so
    # mask/restore have to write it back; otherwise masked text restores to
    # something that differs from the original by three bytes.
    p = tmp_path / "in.txt"
    p.write_bytes(("\ufeffa 13800138000\r\nb\r\n").encode("utf-8"))
    v = str(tmp_path / "v.json")
    r = run(["mask", "-q", str(p), "-V", v])
    assert r.stdout == ("\ufeffa <PHONE_1>\r\nb\r\n").encode("utf-8")

    masked = tmp_path / "m.txt"
    back = tmp_path / "back.txt"
    assert run(["mask", "-q", str(p), "-V", v, "-o", str(masked)]).returncode == 0
    assert masked.read_bytes().startswith(b"\xef\xbb\xbf")
    assert run(["restore", "-q", str(masked), "-V", v, "-o", str(back)]).returncode == 0
    assert back.read_bytes() == p.read_bytes()


def test_stdout_is_exact_bytes_no_added_newline(tmp_path):
    r = run(["mask", "-q", "-V", str(tmp_path / "v.json")], b"no newline 13800138000")
    assert r.stdout == b"no newline <PHONE_1>"


def test_restore_pipe_streams_incrementally_with_split_utf8(tmp_path):
    v = tmp_path / "v.json"
    cc = Coatcheck()
    cc.mask("13800138000")
    cc.vault.save(str(v))
    data = "好<PHONE_1>吗😀<PHO".encode("utf-8")
    env = dict(os.environ, PYTHONPATH=SRC)
    p = subprocess.Popen([sys.executable, "-m", "coatcheck", "restore", "-q", "-V", str(v)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    for i in range(0, len(data), 3):  # 3-byte chunks split multi-byte characters
        p.stdin.write(data[i : i + 3])
        p.stdin.flush()
        time.sleep(0.01)
    p.stdin.close()
    out = p.stdout.read()
    p.wait(timeout=10)
    assert out.decode("utf-8") == "好13800138000吗😀<PHO"


def test_restore_reports_unknown_placeholders(tmp_path):
    v = str(tmp_path / "v.json")
    run(["mask", "-q", "-V", v], b"13800138000")
    f = tmp_path / "r.txt"
    f.write_text("<PHONE_1> <PHONE_7> <EMAIL_2>", encoding="utf-8")
    r = run(["--lang", "en", "restore", str(f), "-V", v])
    assert r.stdout == b"13800138000 <PHONE_7> <EMAIL_2>"
    assert b"EMAIL_2" in r.stderr and b"PHONE_7" in r.stderr and b"restored 1 placeholder" in r.stderr


def test_scan_exit_codes_and_output(tmp_path):
    bad = tmp_path / "a.txt"
    bad.write_text(f"ok\ntel 13800138000\nid {make_id()}\n", encoding="utf-8")
    ok = tmp_path / "b.txt"
    ok.write_text("nothing here\n", encoding="utf-8")
    r = run(["scan", "-q", str(bad)])
    assert r.returncode == 1
    lines = r.stdout.decode().splitlines()
    assert lines[0].startswith(f"{bad}:2:5: PHONE ")
    assert "13800138000" not in r.stdout.decode()  # never echoes the value in full
    assert make_id() not in r.stdout.decode()
    assert run(["scan", "-q", str(ok)]).returncode == 0
    assert run(["scan", "-q", str(ok), str(bad)]).returncode == 1


def test_scan_json(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x\n  a@b.com\n", encoding="utf-8")
    r = run(["scan", "--format", "json", str(f)])
    rows = json.loads(r.stdout)
    assert len(rows) == 1
    row = rows[0]
    assert row["path"] == str(f)
    assert (row["line"], row["col"], row["label"], row["match"]) == (2, 3, "EMAIL", "*******")
    # id is the handle --baseline keys on. It must identify the finding without
    # containing the value, since a baseline file is meant to be committed.
    assert "|EMAIL|" in row["id"]
    assert "a@b.com" not in row["id"]


def test_scan_never_prints_secret_values(tmp_path):
    f = tmp_path / "a.env"
    f.write_text("password=hunter2hunter2\nkey=sk-ant-api03-abcdefghijklmnopqrstuvwx\n", encoding="utf-8")
    r = run(["scan", str(f)])
    out = r.stdout.decode()
    assert "hunter2" not in out and "sk-ant" not in out
    assert "[hidden, 14 chars]" in out


def test_scan_directory_skips_vendor_dirs_and_binaries(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = '13800138000'\n", encoding="utf-8")
    (tmp_path / "node_modules" / "b.js").write_text("13800138000", encoding="utf-8")
    (tmp_path / ".git" / "c").write_text("13800138000", encoding="utf-8")
    (tmp_path / "src" / "img.bin").write_bytes(b"\xff\xfe\x00\x01" * 10)
    # Ask for JSON instead of splitting "path:line:col" on ":": a Windows path
    # begins with a drive letter ("C:\..."), so the colon-separated text form is
    # ambiguous there and would parse as just "C".
    r = run(["scan", "-q", "--format", "json", str(tmp_path)])
    rows = json.loads(r.stdout)
    paths = [row["path"] for row in rows]
    assert len(paths) == 1 and paths[0].endswith("a.py")
    assert r.returncode == 1
    # The text form must still work for the same scan.
    text = run(["scan", "-q", str(tmp_path)])
    assert text.returncode == 1 and text.stdout.decode().startswith(f"{tmp_path}")


def test_scan_ignore_comment(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("TEST = '13800138000'  # coatcheck:ignore\n", encoding="utf-8")
    assert run(["scan", "-q", str(f)]).returncode == 0


def test_scan_stdin():
    r = run(["scan", "-q"], b"call 13800138000")
    assert r.returncode == 1 and r.stdout.startswith(b"<stdin>:1:6: PHONE")


def test_only_skip_allow_rule_options(tmp_path):
    t = b"13800138000 a@b.com E123456 keep@me.com"
    v = str(tmp_path / "v.json")
    assert run(["mask", "-q", "-V", v, "--only", "EMAIL"], t).stdout == b"13800138000 <EMAIL_1> E123456 <EMAIL_2>"
    assert run(["mask", "-q", "-V", v, "--skip", "EMAIL"], t).stdout == b"<PHONE_1> a@b.com E123456 keep@me.com"
    assert run(["mask", "-q", "-V", v, "--allow", "keep@me.com"], t).stdout == b"<PHONE_1> <EMAIL_1> E123456 keep@me.com"
    r = run(["mask", "-q", "-V", v, "--rule", r"EMPLOYEE_ID=\bE\d{6}\b", "--only", "EMPLOYEE_ID"], t)
    assert r.stdout == b"13800138000 a@b.com <EMPLOYEE_ID_1> keep@me.com"


def test_allow_file(tmp_path):
    a = tmp_path / "allow.txt"
    a.write_text("# comment\n\nsupport@corp.com\n", encoding="utf-8")
    r = run(["mask", "-q", "-V", str(tmp_path / "v.json"), "--allow-file", str(a)], b"support@corp.com me@x.com")
    assert r.stdout == b"support@corp.com <EMAIL_1>"


def test_brackets_option(tmp_path):
    v = str(tmp_path / "v.json")
    m = run(["mask", "-q", "-V", v, "--brackets", "double"], b"13800138000")
    assert m.stdout == b"{{PHONE_1}}"
    assert run(["restore", "-q", "-V", v, "--brackets", "double"], m.stdout).stdout == b"13800138000"


@pytest.mark.parametrize(
    "args, stdin, code, fragment",
    [
        (["mask"], b"x", 2, b"--vault"),
        (["restore", "-V", "/nonexistent/v.json"], b"x", 2, b"vault file not found"),
        (["mask", "-V", "v.json", "--rule", "oops"], b"x", 2, b"NAME=REGEX"),
        (["mask", "-V", "v.json", "--rule", "bad_label=x"], b"x", 2, b"invalid label"),
        (["mask", "-V", "v.json", "--rule", "ABC=("], b"x", 2, b"bad --rule"),
        (["mask", "-V", "v.json", "--only", "NOPE"], b"x", 2, b"unknown label"),
        (["mask", "-V", "v.json"], b"\xff\xfe", 2, b"UTF-8"),
        (["mask", "/no/such/file", "-V", "v.json"], b"", 2, b"cannot read"),
    ],
)
def test_error_paths(tmp_path, args, stdin, code, fragment):
    r = run(["--lang", "en", *args], stdin, cwd=str(tmp_path))
    assert r.returncode == code
    assert fragment in r.stderr
    assert b"Traceback" not in r.stderr


def test_corrupt_vault_is_a_clean_error(tmp_path):
    v = tmp_path / "v.json"
    v.write_text("{nope", encoding="utf-8")
    r = run(["--lang", "en", "restore", "-V", str(v)], b"x")
    assert r.returncode == 2 and b"cannot read vault" in r.stderr and b"Traceback" not in r.stderr


def test_failed_mask_does_not_write_vault_or_output(tmp_path):
    out = tmp_path / "o.txt"
    r = run(["mask", "-V", str(tmp_path / "v.json"), "-o", str(out)], b"\xff\xfe")
    assert r.returncode == 2
    assert not out.exists() and not (tmp_path / "v.json").exists()


def test_messages_in_chinese():
    r = run(["--lang", "zh", "restore"], b"")
    assert "未指定映射文件" in r.stderr.decode()
    r = run(["--lang", "zh", "mask", "--help"])
    assert "占位符" in r.stdout.decode()


def test_lang_from_environment(tmp_path):
    env = dict(os.environ, PYTHONPATH=SRC, LANG="zh_CN.UTF-8", COATCHECK_LANG="")
    env.pop("LC_ALL", None)
    env.pop("LC_MESSAGES", None)
    env.pop("COATCHECK_VAULT", None)
    r = subprocess.run([sys.executable, "-m", "coatcheck", "restore"], input=b"", capture_output=True, env=env)
    assert "未指定映射文件" in r.stderr.decode()


def test_labels_and_version():
    assert b"PHONE" in run(["labels"]).stdout
    assert run(["--version"]).stdout.startswith(b"coatcheck ")


def test_main_in_process(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"a@b.com")))
    assert main(["mask", "-q", "-V", str(tmp_path / "v.json")]) == 0
    assert capsys.readouterr().out == "<EMAIL_1>"


# --- performance / pathological input -----------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        "1" * 200_000,
        "1 " * 100_000,
        "a" * 200_000,
        "a@" * 50_000,
        "a." * 100_000 + "@",
        "-----BEGIN PRIVATE KEY-----\n" * 2_000,
        "password=" * 30_000,
        ":" * 100_000,
        "0:" * 50_000,
        "1.1.1." * 40_000,
        "京A" * 60_000,
        "<" * 100_000,
        "< " * 50_000,
        "sk-" + "a" * 200_000,
        "eyJ" + "a" * 100_000,
        ("4111 " * 40_000),
    ],
    ids=lambda s: f"{s[:12]!r}x{len(s)}",
)
def test_pathological_input_is_fast(payload):
    cc = Coatcheck()
    t = time.perf_counter()
    out = cc.mask(payload)
    elapsed = time.perf_counter() - t
    assert cc.restore(out) == payload
    assert elapsed < 5, f"{elapsed:.1f}s"


def test_throughput_on_realistic_text():
    chunk = ("日志 2024-05-01 12:30:45 INFO user=张三 phone=13800138000 ip=10.1.2.3 msg=ok " * 3 + "\n")
    text = chunk * 6000  # about 1.4 MB
    cc = Coatcheck()
    t = time.perf_counter()
    out = cc.mask(text)
    elapsed = time.perf_counter() - t
    assert "13800138000" not in out
    assert elapsed < 10, f"{elapsed:.1f}s for {len(text) / 1e6:.1f} MB"


# --- scan as a CI gate: exclude, ignore file, baseline ------------------------


def test_scan_exclude_glob_skips_dirs_and_files(tmp_path):
    (tmp_path / "keep").mkdir()
    (tmp_path / "skip").mkdir()
    (tmp_path / "keep" / "a.py").write_text("13800138000\n", encoding="utf-8")
    (tmp_path / "skip" / "b.py").write_text("13800138000\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("13800138000\n", encoding="utf-8")
    r = run(["scan", "-q", "--exclude", "skip", "--exclude", "*.md", str(tmp_path)])
    out = r.stdout.decode()
    assert "a.py" in out
    assert "b.py" not in out and "notes.md" not in out
    assert r.returncode == 1


def test_scan_ignore_file_is_explicit_and_skips_comments(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "vendor").mkdir()
    (tmp_path / "src" / "a.py").write_text("13800138000\n", encoding="utf-8")
    (tmp_path / "vendor" / "b.py").write_text("13800138000\n", encoding="utf-8")
    ignore = tmp_path / "ignore.txt"
    ignore.write_text("# sample data\n\nvendor\n", encoding="utf-8")
    r = run(["scan", "-q", "--ignore-file", str(ignore), str(tmp_path)])
    out = r.stdout.decode()
    assert "a.py" in out and "b.py" not in out


def test_scan_baseline_accepts_known_and_reports_only_new(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("call 13800138000\n", encoding="utf-8")
    base = str(tmp_path / "baseline.json")

    created = run(["scan", "-q", "--baseline", base, "--update-baseline", str(f)])
    assert created.returncode == 0, created.stderr
    assert os.path.exists(base)

    # Nothing changed, so the gate passes even though there is a finding.
    assert run(["scan", "-q", "--baseline", base, str(f)]).returncode == 0

    f.write_text("call 13800138000\nand 13900139000\n", encoding="utf-8")
    r = run(["scan", "-q", "--baseline", base, str(f)])
    assert r.returncode == 1
    assert r.stdout.decode().count("PHONE") == 1  # only the new number is reported


def test_scan_baseline_never_stores_the_value(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("call 13800138000\n", encoding="utf-8")
    base = tmp_path / "baseline.json"
    run(["scan", "-q", "--baseline", str(base), "--update-baseline", str(f)])
    raw = base.read_text(encoding="utf-8")
    assert "13800138000" not in raw
    assert "PHONE" in raw


def test_scan_baseline_survives_the_finding_moving_down(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("call 13800138000\n", encoding="utf-8")
    base = str(tmp_path / "baseline.json")
    run(["scan", "-q", "--baseline", base, "--update-baseline", str(f)])
    # The id must key on the value, not the line number, or every unrelated edit
    # above a finding would turn CI red.
    f.write_text("header\nmore context\ncall 13800138000\n", encoding="utf-8")
    assert run(["scan", "-q", "--baseline", base, str(f)]).returncode == 0


def test_scan_missing_baseline_is_an_error_not_a_pass(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("call 13800138000\n", encoding="utf-8")
    r = run(["scan", "-q", "--baseline", str(tmp_path / "nope.json"), str(f)])
    assert r.returncode == 2
    assert b"not found" in r.stderr


def test_scan_update_baseline_needs_a_baseline_path(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("call 13800138000\n", encoding="utf-8")
    r = run(["scan", "-q", "--update-baseline", str(f)])
    assert r.returncode == 2
    assert b"--baseline" in r.stderr


# --- non-UTF-8 files must not be silently skipped (K1) ------------------------


def test_scan_does_not_pass_a_gbk_directory_as_clean(tmp_path):
    # A directory whose only content is a GBK file with a phone number used to
    # report "no sensitive data found" and exit 0. The file was never read.
    d = tmp_path / "gbk"
    d.mkdir()
    (d / "gbk.txt").write_bytes("手机 13800138000\n".encode("gbk"))
    r = run(["scan", "-q", str(d)])
    assert r.returncode == 2
    assert b"could not be read as UTF-8" in r.stderr
    assert b"gbk.txt" in r.stderr
    assert b"no sensitive data found" not in r.stderr


def test_scan_skip_unreadable_accepts_the_gap_but_still_warns(tmp_path):
    d = tmp_path / "gbk"
    d.mkdir()
    (d / "gbk.txt").write_bytes("手机 13800138000\n".encode("gbk"))
    r = run(["scan", "-q", "--skip-unreadable", str(d)])
    assert r.returncode == 0
    assert b"could not be read as UTF-8" in r.stderr


def test_scan_reports_findings_even_when_some_files_are_unreadable(tmp_path):
    (tmp_path / "good.txt").write_text("call 13800138000\n", encoding="utf-8")
    (tmp_path / "bad.txt").write_bytes("手机 13900139000\n".encode("gbk"))
    r = run(["scan", "-q", str(tmp_path)])
    # Incomplete scan -> 2, but the finding that WAS found must not be swallowed.
    assert r.returncode == 2
    assert b"good.txt" in r.stdout
    assert b"could not be read as UTF-8" in r.stderr


def test_scan_ignores_binary_files_without_complaint(tmp_path):
    (tmp_path / "a.txt").write_text("nothing here\n", encoding="utf-8")
    (tmp_path / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(64)))
    r = run(["scan", str(tmp_path)])
    assert r.returncode == 0
    assert b"binary" not in r.stderr


def test_scan_naming_a_binary_file_explicitly_is_an_error(tmp_path):
    img = tmp_path / "img.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(64)))
    r = run(["scan", str(img)])
    assert r.returncode == 2
    assert b"binary" in r.stderr


def test_mask_refuses_a_binary_input_instead_of_mangling_it(tmp_path):
    img = tmp_path / "img.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(64)))
    r = run(["mask", str(img), "-V", str(tmp_path / "v.json")])
    assert r.returncode == 2
    assert b"binary" in r.stderr


# --- structured input: --as json / csv / lines ---------------------------------


def test_mask_and_restore_json_via_cli(tmp_path):
    src = tmp_path / "in.json"
    original = '{\n  "phone": "13800138000",\n  "note": "ok"\n}'
    src.write_bytes(original.encode("utf-8"))
    vault = str(tmp_path / "v.json")
    masked = tmp_path / "m.json"
    back = tmp_path / "back.json"

    r = run(["mask", "-q", "--as", "json", str(src), "-V", vault, "-o", str(masked)])
    assert r.returncode == 0, r.stderr
    text = masked.read_text(encoding="utf-8")
    assert '"phone": "<PHONE_1>"' in text
    assert json.loads(text)["note"] == "ok"  # still valid JSON

    r = run(["restore", "-q", "--as", "json", str(masked), "-V", vault, "-o", str(back)])
    assert r.returncode == 0, r.stderr
    assert back.read_bytes() == src.read_bytes()


def test_mask_json_reports_invalid_input(tmp_path):
    src = tmp_path / "bad.json"
    src.write_text('{"a": "oops}', encoding="utf-8")
    r = run(["mask", "-q", "--as", "json", str(src), "-V", str(tmp_path / "v.json")])
    assert r.returncode == 2
    assert b"json" in r.stderr.lower()


def test_mask_csv_via_cli(tmp_path):
    src = tmp_path / "in.csv"
    # write_bytes: Path.write_text translates "\n" to CRLF on Windows, and then the
    # preserved line ending would be CRLF for reasons that have nothing to do with
    # the code under test.
    src.write_bytes(b"name,phone\nalice,13800138000\n")
    r = run(["mask", "-q", "--as", "csv", str(src), "-V", str(tmp_path / "v.json")])
    assert r.returncode == 0, r.stderr
    assert r.stdout.decode("utf-8") == "name,phone\nalice,<PHONE_1>\n"


def test_mask_lines_via_cli_keeps_crlf(tmp_path):
    src = tmp_path / "in.log"
    src.write_bytes(b"a 13800138000\r\nb nothing\r\n")
    r = run(["mask", "-q", "--as", "lines", str(src), "-V", str(tmp_path / "v.json")])
    assert r.returncode == 0, r.stderr
    assert r.stdout == b"a <PHONE_1>\r\nb nothing\r\n"
