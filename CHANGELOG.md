# Changelog

Notable changes per release. Versions follow [Semantic Versioning](https://semver.org/).

## 0.2.0 — 2026-12-12

### Added

- **Structured input.** `mask --as json|csv|lines` (and `restore --as ...`), with the
  same helpers available from Python as `mask_json` / `restore_json`,
  `mask_csv` / `restore_csv`, `mask_lines` / `restore_lines`. A JSON document stays
  valid even when a restored value contains a quote or a backslash, which plain text
  substitution cannot promise. CSV quoting is normalized; line mode isolates each
  record. YAML is not supported — the standard library has no parser and adding one
  would break the zero-dependency rule.
- **Enough to use `scan` as a CI gate.** `--exclude`, `--ignore-file`, `--baseline`
  and `--update-baseline`. Baseline entries are keyed by path, type and a hash of the
  value, so the file is safe to commit and does not go stale when lines move.
- **`scan --skip-unreadable`**, for when you know some files are not UTF-8 and want to
  accept that explicitly.
- **`examples/openai_chat.py`**: a real round trip over the OpenAI-compatible chat API
  using only the standard library, restoring placeholders while the reply streams in.
  Any compatible endpoint works through `OPENAI_BASE_URL` / `OPENAI_MODEL`.
- **`Vault.track()`** and **`VaultConflict`** are public API.

### Changed

- **`Vault.save` refuses to overwrite a vault that changed since it was read.** Two
  processes masking into the same vault used to clobber each other silently, and one
  conversation's placeholders would restore to the other's values. This is now a
  `VaultConflict` error and nothing is written.
- **`scan` exits 2 when a file could not be read as UTF-8**, instead of reporting a
  clean result. Reporting "nothing found" while never having opened the file was the
  worse answer. `--skip-unreadable` restores the old exit codes.
- **`mask` and `restore` refuse binary input** rather than decoding it as text.
- **Fewer false positives.** Version strings (`version 10.1.2.3`, `1.2.3.4-release`)
  and RFC 5737 documentation addresses are no longer reported as IPs; default
  arguments such as `pwd=None` are no longer secrets; a single decimal point no
  longer turns a number into an international phone number.

### Fixed

- **UTF-8 BOM is preserved.** `mask` and `restore` write it back, so a BOM-bearing
  file round-trips through the CLI byte for byte.
- **Generated JSON uses LF on every platform**, so the vault and the baselines do not
  differ between Windows and Linux for no reason.

### Internal

- Labeled corpus (`corpus/`) with precision/recall measurement, enforced in CI.
- `mypy --strict` on `src/coatcheck`, enforced in CI.
- CI matrix extended to Windows (Python 3.8 and 3.13); actions upgraded to
  `checkout@v6` and `setup-python@v7`.

## 0.1.0 — 2026-12-11

First tagged release. Reversible masking of PII and secrets before text goes to a
model, then restoration afterwards: PRC resident ID cards, mobile and landline
numbers, bank cards, Unified Social Credit Codes and licence plates alongside
emails, IP addresses, URL credentials, bearer tokens, JWTs, PEM private keys and
vendor API keys. Vault-backed mapping, a streaming restorer that handles a
placeholder split across chunks, and `scan` for CI and pre-commit.
