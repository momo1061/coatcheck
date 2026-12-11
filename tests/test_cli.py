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
    src = tmp_path / "in.txt"
    src.write_text("联系 13800138000 或 a@b.com\n", encoding="utf-8")
    v = str(tmp_path / "v.json")
    r = run(["--lang", "en", "mask", str(src), "-V", v, "-o", str(tmp_path / "m.txt")])
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "m.txt").read_text(encoding="utf-8") == "联系 <PHONE_1> 或 <EMAIL_1>\n"
    assert b"masked 2 value(s) into 2 placeholder(s)" in r.stderr
    r = run(["restore", str(tmp_path / "m.txt"), "-V", v])
    assert r.returncode == 0
    assert r.stdout.decode("utf-8") == "联系 13800138000 或 a@b.com\n"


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
    p = tmp_path / "in.txt"
    p.write_bytes("﻿a 13800138000\r\nb\r\n".encode("utf-8"))
    r = run(["mask", "-q", str(p), "-V", str(tmp_path / "v.json")])
    assert r.stdout == b"a <PHONE_1>\r\nb\r\n"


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
    assert rows == [{"path": str(f), "line": 2, "col": 3, "label": "EMAIL", "match": "*******"}]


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
    r = run(["scan", "-q", str(tmp_path)])
    paths = [ln.split(":")[0] for ln in r.stdout.decode().splitlines()]
    assert len(paths) == 1 and paths[0].endswith("a.py")
    assert r.returncode == 1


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
