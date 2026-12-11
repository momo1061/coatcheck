"""Mask -> (pretend) LLM -> restore, without any network or API key.

Run:  python examples/chat_roundtrip.py

`fake_llm` stands in for a real model. It does what real models do to
placeholders: it repeats them, lower-cases one, adds spaces inside another,
and streams its answer in chunks that cut placeholders in half.
"""

from coatcheck import Coatcheck

TICKET = """\
Customer: 张伟, phone 138-0013-8000, email zhang.wei@example.com
Card on file: 4111 1111 1111 1111. Server 10.1.2.3.
Please draft a reply."""


def fake_llm(prompt: str):
    """Yield the 'model' answer in awkward chunks."""
    assert "13800138000" not in prompt and "zhang.wei" not in prompt  # the model never sees the data
    answer = (
        "Hi, we reached you on <PHONE_1> and will confirm by mail to <email_1>.\n"
        "The card < BANK_CARD_1 > was not charged. Checked host <IP_1>; ref <TICKET_9> unchanged."
    )
    for i in range(0, len(answer), 7):  # 7-char chunks split placeholders
        yield answer[i : i + 7]


def main() -> None:
    cc = Coatcheck()
    prompt = cc.mask(TICKET)
    print("--- sent to the model ---")
    print(prompt)

    print("\n--- streamed back, restored on the fly ---")
    sr = cc.stream_restorer()
    pieces = []
    for chunk in fake_llm(prompt):
        pieces.append(sr.feed(chunk))
    pieces.append(sr.flush())
    streamed = "".join(pieces)
    print(streamed)

    # The streamed result equals restoring the whole reply at once.
    full = "".join(fake_llm(prompt))
    assert streamed == cc.restore(full)
    assert "<TICKET_9>" in streamed  # unknown placeholders are left alone


if __name__ == "__main__":
    main()
