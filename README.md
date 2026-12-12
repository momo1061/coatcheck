# coatcheck

[中文说明](README.zh-CN.md)

Mask sensitive data before you send text to an LLM, then put it back in the reply.

You hand over your coat (the real values), get a ticket (a placeholder such as `<PHONE_1>`), and trade the ticket back for the coat when the model has answered. The model never sees the phone number, ID card, API key or password. You still get a reply that mentions them.

```text
Call 13800138000 or mail zhang@example.com
        │ mask
        ▼
Call <PHONE_1> or mail <EMAIL_1>          ──►  LLM  ──►  "Sure, I will call <PHONE_1> and write to < email_1 >."
                                                                │ restore
                                                                ▼
                                          "Sure, I will call 13800138000 and write to zhang@example.com."
```

- **Reversible.** Placeholders map back to the exact original text, byte for byte. A fuzz test checks this on random input.
- **Understands mainland China data.** Resident ID numbers (date and ISO 7064 check digit), mobile and landline numbers, bank cards (issuer range and Luhn), Unified Social Credit Codes (GB 32100 check digit), licence plates including new-energy plates.
- **Few false positives.** Anything with a check digit is validated, so most look-alikes are rejected. That lowers the odds rather than removing them: a random 16-digit number still passes the card checks about 3% of the time, so a stray order number is occasionally flagged. Version strings and documentation addresses are no longer reported as IPs. Variable names such as `password = new_password` are not reported as secrets.
- **Works on streams.** A placeholder split across two chunks (`<PHO` + `NE_1>`) is restored correctly, so you can restore while the model is still typing.
- **Tolerates model reformatting.** `< phone_1 >` and `<Phone_1>` are restored too. Placeholders the vault does not know are left as they are.
- **No dependencies.** Pure standard library, Python 3.8+. One CLI, one importable library.

## Install

```bash
pip install coatcheck
```

From source instead, if you want the examples, the corpus or the scripts:

```bash
git clone https://github.com/momo1061/coatcheck && cd coatcheck
pip install -e ".[test]"
```

Requires Python 3.8 or newer. No runtime dependencies.

## Command line

```bash
# 1. Mask. The mapping is saved to vault.json (created, or extended if it exists).
coatcheck mask ticket.txt --vault vault.json > masked.txt

# 2. Send masked.txt to the model however you like.

# 3. Restore the reply. Reads stdin and restores while it streams.
cat reply.txt | coatcheck restore --vault vault.json
```

With the sample in `examples/support_ticket.txt`:

```text
$ coatcheck mask examples/support_ticket.txt --vault vault.json
masked 7 value(s) into 7 placeholder(s); vault: vault.json
warning: the vault contains the original values in plain text; keep it private and out of git
Customer: 张伟, phone <PHONE_1> (backup <PHONE_2>)
Email: <EMAIL_1>
ID card: <ID_CARD_1>
Card on file: <BANK_CARD_1>
Server: <IP_1>, DB_URL=postgres://admin:<SECRET_1>@db.internal:5432/crm
Issue: login fails since the last deploy. Please summarise and draft a reply.
```

The masked text goes to stdout and the summary to stderr, so pipes stay clean. Set `COATCHECK_VAULT=path` to skip `--vault`. Messages follow `LANG`; force one with `--lang zh` or `--lang en`.

| Option | Meaning |
|---|---|
| `--only PHONE,EMAIL` / `--skip IP` | Choose which labels are detected. `coatcheck labels` lists them. |
| `--allow VALUE`, `--allow-file FILE` | Values that must never be masked (a support address, a test number). |
| `--rule 'NAME=REGEX'` | Add your own entity, e.g. `--rule 'EMPLOYEE_ID=\bE\d{6}\b'` or `--rule 'PERSON=张伟\|李四'`. |
| `--brackets angle\|square\|brace\|double` | Placeholder style: `<X_1>`, `[X_1]`, `{X_1}`, `{{X_1}}`. Use the same style for `restore`. |
| `--merge-variants` | Give `A@B.com` and `a@b.com`, or `138 0013 8000` and `13800138000`, one placeholder. Restore then writes the first form seen. |
| `-o FILE`, `-q` | Write to a file; silence the stderr summary. |

## Python

```python
from coatcheck import Coatcheck

cc = Coatcheck()
prompt = cc.mask("Call 13800138000 or mail zhang@example.com")
# 'Call <PHONE_1> or mail <EMAIL_1>'

cc.restore("Sure, I will call <PHONE_1> and write to < email_1 >.")
# 'Sure, I will call 13800138000 and write to zhang@example.com.'
```

One `Coatcheck` keeps one vault, so the turns of a conversation share numbering and one `restore()` undoes all of them. The same value always gets the same placeholder, which lets the model see that two mentions are the same person.

Streaming:

```python
sr = cc.stream_restorer()
for chunk in llm_stream(prompt):
    print(sr.feed(chunk), end="")
print(sr.flush(), end="")
```

Structured output. Restore the parsed object, not the JSON text, because a restored value containing a quote or backslash would break the JSON:

```python
data = cc.restore_obj(json.loads(reply))      # strings, keys and values, at any depth
```

Custom rules and persistence:

```python
from coatcheck import Coatcheck, Detector, Vault

cc = Coatcheck(
    extra=[Detector.custom("EMPLOYEE_ID", r"\bE\d{6}\b"), Detector.custom("PERSON", "张伟|李四")],
    skip=["IP"],
)
cc.mask("张伟 (E123456) 登录自 10.1.2.3")   # '<PERSON_1> (<EMPLOYEE_ID_1>) 登录自 10.1.2.3'

cc.vault.save("vault.json")                  # written atomically; mode 0600 on POSIX
cc = Coatcheck(vault=Vault.load("vault.json"))
```

Two runnable demos.

`examples/chat_roundtrip.py` needs no network and no key: a fake model lower-cases one placeholder, spaces out another, and splits a third across chunks, so you can watch restore keep up with a badly behaving model.

`examples/openai_chat.py` talks to a real model over the OpenAI-compatible chat API using nothing but the standard library, and restores placeholders while the reply is still arriving:

```bash
export OPENAI_API_KEY=...            # any OpenAI-compatible key
python examples/openai_chat.py "联系 13800138000 或 a@b.com，帮我回一条短信"

# another provider, or a model running on your own machine:
export OPENAI_BASE_URL=http://localhost:11434/v1
export OPENAI_MODEL=qwen2.5:7b
```

The system prompt asks the model to hand every placeholder back verbatim. `--show-masked` prints exactly what was sent, and `-V vault.json` saves the mapping so the same reply can be restored again later.

## Structured input: JSON, CSV, logs

Free text can be masked in place. JSON cannot: a restored value containing a quote or a backslash would end the string early and corrupt everything after it. Pass `--as` and the document stays valid:

```bash
coatcheck mask    --as json config.json -V vault.json -o masked.json
coatcheck restore --as json reply.json  -V vault.json -o restored.json

coatcheck mask --as csv export.csv -V vault.json
coatcheck mask --as lines app.log  -V vault.json
```

The same helpers are available from Python:

```python
from coatcheck import Coatcheck, mask_json, restore_json

cc = Coatcheck()
masked = mask_json(open("config.json", encoding="utf-8").read(), cc)  # values only
reply = restore_json(model_reply, cc)                                 # stays valid JSON
```

Three things worth knowing:

- **`--as json`** decodes each string, changes it and re-encodes it, so a value containing a quote comes back properly escaped. Only strings that actually change are re-encoded, so indentation and key order survive untouched. Object keys are left alone unless you pass `--mask-keys`.
- **`--as csv`** re-serializes through the csv module, which normalizes quoting: a cell that gains a comma after restoring comes back wrapped in quotes.
- **`--as lines`** treats each line on its own, so one awkward line cannot affect the rest. The cost is that structures spanning lines are invisible — a PEM private key block is *not* found in this mode. Use the default text mode for input that might contain one.

## What it detects

| Label | Detects | Validation |
|---|---|---|
| `ID_CARD` | PRC resident ID, 18 digits | real birth date, ISO 7064 MOD 11-2 check character |
| `PHONE` | PRC mobile (`138-0013-8000`, `+86 …`, `0086…`), international numbers written with `+` | prefix `1[3-9]`, exact length, no adjacent letters or digits |
| `TEL` | PRC landline with area code, 400/800 numbers | separator required after the area code |
| `BANK_CARD` | Visa, Mastercard, Amex, JCB, UnionPay and other 6xxx cards, plain or grouped | issuer range, length, Luhn |
| `USCC` | Unified Social Credit Code | GB 32100 check character; an all-digit code also needs a nearby keyword such as 信用代码 or 税号 |
| `PLATE` | PRC licence plates, including new-energy and police/learner plates | province, letter set without I and O, at least three digits |
| `EMAIL` | email addresses | |
| `IP` | IPv4, IPv6 | skips `127.x`, `0.0.0.0` and `Chrome/120.0.0.0`-style versions |
| `API_KEY` | OpenAI, Anthropic, GitHub, GitLab, AWS, Google, Slack, Stripe, Hugging Face, npm, Alibaba Cloud, Tencent Cloud | vendor prefixes and lengths |
| `JWT` | JSON Web Tokens | |
| `PRIVATE_KEY` | PEM private key blocks | needs the matching END line |
| `SECRET` | `password=…` style assignments, passwords inside URLs, `Bearer` tokens, `密码：…` | skips placeholders, `None`, env lookups, `self.password`, `getpass()`, `${VAR}`, and snake_case or camelCase names |

When two matches overlap, the one with higher priority wins, then the longer one. An ID card is never also reported as a bank card.

## Scan mode for CI and pre-commit

`coatcheck scan` reports without changing anything. It exits with 1 when something is found, 0 when clean, and 2 on an error.

```text
$ coatcheck scan src/ docs/
src/seed.py:12:20: PHONE 13*******00
src/config.py:5:14: SECRET [hidden, 8 chars]
```

It prints the position and a shortened form, never the value. Credentials are shown only as a length. Add `# coatcheck:ignore` to a line to accept it. `--format json` gives machine-readable output. Directories are walked recursively, skipping `.git`, `node_modules`, virtualenvs and build metadata. Binary files are ignored.

Files that are text but **not UTF-8** (a GBK or Latin-1 log, say) are not silently skipped: they are listed on stderr and the command exits 2, because reporting "nothing found" while never having opened a file is worse than failing. Pass `--skip-unreadable` to accept the gap explicitly. Convert them with `iconv` if you want their contents checked.

### Excluding paths

`--exclude GLOB` skips matching paths and is repeatable; a bare name also skips everything under it. `--ignore-file FILE` reads one glob per line, where `#` starts a comment. Matching is case-sensitive, so a pattern means the same thing on Windows and Linux.

```text
# .coatcheckignore
tests/          # fixtures hold sample data on purpose
corpus/
docs/*.md
```

Neither is ever picked up automatically. You have to pass `--ignore-file`, so scanning someone else's directory cannot be switched off by a file sitting inside it — the same reason `mask` ignores `coatcheck:ignore`.

### Failing only on new findings

On a codebase that already contains sample numbers, a plain `scan` fails forever. `--baseline FILE` records the findings you have decided to accept. It keys each one by file, type and a hash of the value — the value itself is never written, so the baseline is safe to commit and cannot be reversed. Only findings *not* in the baseline are printed, and only those make it exit 1.

```bash
# 1. accept what is there right now
coatcheck scan -q --baseline .coatcheckbaseline.json --update-baseline .

# 2. gate on anything added later
coatcheck scan -q --baseline .coatcheckbaseline.json .
```

A missing baseline file is an error (exit 2), not a pass, so a typo in the path cannot silently disable the gate. Ids contain no line numbers, so an unrelated edit above a finding does not turn CI red. This repository runs exactly that command against itself.

pre-commit, using this repository as the hook source:

```yaml
repos:
  - repo: https://github.com/momo1061/coatcheck
    rev: v0.2.0
    hooks:
      - id: coatcheck-scan
```

or as a local hook if you have already installed the package:

```yaml
repos:
  - repo: local
    hooks:
      - id: coatcheck
        name: coatcheck
        entry: coatcheck scan
        language: system
        types: [text]
```

GitHub Actions:

```yaml
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install git+https://github.com/momo1061/coatcheck
- run: coatcheck scan -q --ignore-file .coatcheckignore --baseline .coatcheckbaseline.json .
```

`mask` ignores `coatcheck:ignore`. Text you are about to send to a model may come from someone else, and it must not be able to switch masking off.

## Security notes and limits

Read these before you rely on it.

- **The vault holds the originals in plain text.** `coatcheck` writes it with mode 0600 through a temp file and rename, so a crash cannot leave half a file. Mode 0600 is a POSIX concept: on Windows the call is a no-op, so the vault inherits the directory's ACL and other local accounts may be able to read it. A save is also refused if the vault changed since it was read, so two processes masking into the same vault cannot silently overwrite each other's placeholders — re-run the command and it picks up the current state. Treat it like a credential either way. `.gitignore` already excludes `vault.json`. Delete it when the conversation is over.
- **It finds patterns, not meaning.** Names, street addresses, company names, diagnoses and anything else without a fixed shape are not detected. Add `--rule` entries for the names you know, or put a name-recognition step in front. Free text can still identify a person even with every number masked.
- **Placeholders reveal type and count.** The model learns that there are two phone numbers and one email, and which mentions are the same.
- **Cards and IDs are limited to known formats.** Only 18-digit resident IDs are checked (not the old 15-digit form). Bank cards outside the Visa, Mastercard, Amex, JCB and 6xxx ranges are not detected. Landlines without a separator after the area code (`01062345678`) are not detected, to avoid matching arbitrary digit runs.
- **Restore depends on the model keeping the placeholder.** Case and spacing changes are handled. A model that translates, rewrites or drops `<PHONE_1>` cannot be undone. Ask it to copy placeholders unchanged.
- **This is not a compliance certification.** It reduces what leaves your machine. Whether that satisfies PIPL, GDPR or your own policy is a separate question.
- **Untrusted placeholders in input.** If the text you mask already contains something shaped like `<PHONE_1>`, that id is reserved or wrapped as a literal, so it cannot be mistaken for one of yours and expanded into a real value.

Performance: 1.5 MB of log text is masked in about 0.5 s (measured on a shared Linux sandbox, so treat it as a rough figure). A set of adversarial inputs (long digit runs, `a.a.a.…`, unterminated PEM headers, repeated `password=`) runs in linear time, and the suite includes timing checks for them.

## Development

```bash
pip install -e ".[test]"
python -m pytest
```

The tests build all check-digit fixtures from the algorithms instead of hard-coding them, cover false positives as well as hits, and fuzz the mask/restore round trip.

## Authors

[momo1061](https://github.com/momo1061) and Claude (Anthropic). Claude wrote the code, tests and documentation in a working session with momo1061, who chose the project and publishes it.

## License

MIT
