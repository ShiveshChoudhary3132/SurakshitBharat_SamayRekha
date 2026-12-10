"""PAT-SEQUENCE: the same chain of steps across kinds of record, repeated."""
from pattern_kit import Kit


def episode(k, day, hh, amount=5000000):
    k.add("CALL", f"2026-11-{day:02d} {hh}:00", "5550000007", "5550000009", file="cdr.csv", device="telco_A")
    k.add("TXN", f"2026-11-{day:02d} {hh}:10", "CUBK:1111", "NGCB:2222", file="stmt.pdf", device="bank_CUBK",
          dir="DR", owner_key="CUBK:1111", amount_paise=amount)
    k.add("MESSAGE", f"2026-11-{day:02d} {hh}:15", "Payer", "Boss", file="chat.txt")


def background(k):
    """Ordinary chat every hour, 09:00-20:00, 1-6 Nov: the case is active far longer than the episodes."""
    for d in range(1, 7):
        for h in range(9, 21):
            k.add("MESSAGE", f"2026-11-{d:02d} {h:02d}:40", "X", "Y", file="other.txt", device="tablet")


def test_call_then_payment_then_message_three_times_is_one_sequence():
    k = Kit()
    background(k)
    for d, hh in [(1, "10"), (3, "15"), (6, "11")]:
        episode(k, d, hh)
    fs = k.run("PAT-SEQUENCE")
    assert len(fs) == 1, [f["title"] for f in fs]
    f = fs[0]
    assert f["title"].startswith("Repeated sequence ×3: call") and "then payment" in f["title"] and "then message" in f["title"]
    assert len(k.cited(f["id"])) == 9


def test_once_is_not_a_pattern_and_slow_steps_do_not_chain():
    k = Kit()
    background(k)
    episode(k, 1, "10")
    # a second "episode" whose steps are hours apart
    k.add("CALL", "2026-11-03 09:00", "5550000007", "5550000009", file="cdr.csv", device="telco_A")
    k.add("TXN", "2026-11-03 13:00", "CUBK:1111", "NGCB:2222", file="stmt.pdf", device="bank_CUBK",
          dir="DR", owner_key="CUBK:1111")
    assert k.run("PAT-SEQUENCE") == []


def test_chat_back_and_forth_alone_is_not_a_sequence():
    k = Kit()
    for d in range(1, 6):
        k.add("MESSAGE", f"2026-11-{d:02d} 10:00", "A", "B", file="chat.txt")
        k.add("MESSAGE", f"2026-11-{d:02d} 10:02", "B", "A", file="chat.txt")
    assert k.run("PAT-SEQUENCE") == []


def test_steps_that_fill_the_whole_case_repeat_by_chance_and_are_not_reported():
    k = Kit()  # no background: the three episodes are all the case has, so the chain is no surprise
    for d, hh in [(1, "10"), (3, "15"), (6, "11")]:
        episode(k, d, hh)
    assert k.run("PAT-SEQUENCE") == []
