"""Vault persistence: atomic writes and the concurrent-writer guard.

Before the guard, two processes that loaded the same vault, masked, and saved would
silently overwrite each other: the later save won, ids collided, and one
conversation's placeholders restored to the other conversation's values. These
tests pin the behaviour that turns that into an error.
"""

import pytest

from coatcheck import Coatcheck, Vault, VaultConflict
from coatcheck.cli import main


def test_second_writer_is_refused_after_the_first_saved(tmp_path):
    # The exact K6 scenario: start from an empty vault, let two copies each add a
    # phone number, then save both. The second save must fail rather than overwrite.
    path = str(tmp_path / "base.json")
    Coatcheck().vault.save(path)

    first = Coatcheck(vault=Vault.load(path))
    second = Coatcheck(vault=Vault.load(path))
    first.mask("call 13800138000")  # adds PHONE_1
    second.mask("call 13900139000")  # also wants PHONE_1 - the collision

    first.vault.save(path)
    with pytest.raises(VaultConflict) as exc:
        second.vault.save(path)
    assert exc.value.path == path


def test_refused_write_leaves_the_first_mapping_intact(tmp_path):
    path = str(tmp_path / "base.json")
    Coatcheck().vault.save(path)

    first = Coatcheck(vault=Vault.load(path))
    second = Coatcheck(vault=Vault.load(path))
    first.mask("call 13800138000")
    second.mask("call 13900139000")
    first.vault.save(path)
    with pytest.raises(VaultConflict):
        second.vault.save(path)

    # The whole point of refusing: <PHONE_1> still restores to the first writer's value.
    assert Coatcheck(vault=Vault.load(path)).restore("<PHONE_1>") == "13800138000"


def test_an_idempotent_save_is_not_a_conflict(tmp_path):
    # Rewriting identical content changes nothing, so the logical state is still the
    # one the other copy read. Failing here would make ordinary retries a nuisance.
    path = str(tmp_path / "v.json")
    seed = Coatcheck()
    seed.mask("call 13800138000")
    seed.vault.save(path)

    first = Coatcheck(vault=Vault.load(path))
    second = Coatcheck(vault=Vault.load(path))
    first.mask("call 13800138000")  # already in the vault, so nothing is added
    first.vault.save(path)
    second.mask("call 13900139000")  # genuinely new
    second.vault.save(path)
    assert len(Vault.load(path)) == 2


def test_saving_the_same_vault_twice_is_allowed(tmp_path):
    path = str(tmp_path / "v.json")
    vault = Vault()
    vault.issue("PHONE", "13800138000", "13800138000")
    vault.save(path)
    vault.issue("PHONE", "13900139000", "13900139000")
    vault.save(path)
    assert len(Vault.load(path)) == 2


def test_conflict_is_detected_when_the_file_appears_after_tracking(tmp_path):
    # Both processes started before the vault existed. Creating it is the same race
    # as updating it, so it has to be caught too.
    path = str(tmp_path / "v.json")
    first = Vault()
    second = Vault()
    first.track(path)
    second.track(path)
    first.save(path)
    with pytest.raises(VaultConflict):
        second.save(path)


def test_saving_to_a_different_path_is_not_a_conflict(tmp_path):
    first_path = str(tmp_path / "a.json")
    second_path = str(tmp_path / "b.json")
    vault = Vault()
    vault.issue("PHONE", "x", "x")
    vault.save(first_path)
    vault.save(second_path)  # a different file, so nothing to conflict with
    assert len(Vault.load(second_path)) == 1


def test_cli_reports_a_conflict_and_writes_no_output(tmp_path, monkeypatch, capsys):
    from coatcheck import cli as cli_mod

    src = tmp_path / "in.txt"
    src.write_text("call 13800138000\n", encoding="utf-8")
    out = tmp_path / "out.txt"
    vault_path = str(tmp_path / "v.json")

    def conflicting_save(self, path):
        raise VaultConflict(path)

    monkeypatch.setattr(cli_mod.Vault, "save", conflicting_save)
    rc = cli_mod.main(["--lang", "en", "mask", "-q", "-V", vault_path, str(src), "-o", str(out)])

    assert rc == 2
    assert "changed while this command was running" in capsys.readouterr().err
    # Masked output without a saved vault cannot be undone, so nothing may be written.
    assert not out.exists()
