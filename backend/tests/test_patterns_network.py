"""PAT-SHORT-LIVED and PAT-SHARED-CONTACT: the contact network."""
from pattern_kit import Kit


def background(k, days=range(1, 7)):
    for d in days:
        k.add("CALL", f"2026-11-{d:02d} 10:00", "5550000009", "5550000001", file="cdr.csv", device="telco_A",
              subscriber="5550000009")


def test_a_number_busy_for_a_day_then_gone_is_short_lived():
    k = Kit()
    background(k)
    for i in range(7):
        k.add("CALL", f"2026-11-03 1{i}:30", "5550000666", "5550000009", file="cdr.csv", device="telco_A",
              subscriber="5550000009")
    fs = k.run("PAT-SHORT-LIVED")
    assert [f["title"].split(",")[0] for f in fs] == ["Short-lived contact: 5550000666"]


def test_short_lived_needs_a_long_enough_case_and_enough_contacts():
    k = Kit()
    background(k, days=[1, 2])  # case covers about a day
    for i in range(7):
        k.add("CALL", f"2026-11-02 1{i}:30", "5550000666", "5550000009", file="cdr.csv", device="telco_A",
              subscriber="5550000009")
    assert k.run("PAT-SHORT-LIVED") == []
    k2 = Kit()
    background(k2)
    for i in range(3):  # too few
        k2.add("CALL", f"2026-11-03 1{i}:30", "5550000666", "5550000009", file="cdr.csv", device="telco_A",
               subscriber="5550000009")
    assert k2.run("PAT-SHORT-LIVED") == []


def test_an_account_paid_by_one_record_owner_and_paying_another_is_shared():
    k = Kit()
    k.add("TXN", "2026-11-01 10:00", "CUBK:1111", "NGCB:2222", file="victim.pdf", device="bank_CUBK",
          dir="DR", owner_key="CUBK:1111", owner_name="RAVI")
    k.add("TXN", "2026-11-01 10:05", "NGCB:2222", "CUBK:1111", file="mule.pdf", device="bank_NGCB",
          dir="CR", owner_key="NGCB:2222", owner_name="MULE ONE")
    k.add("TXN", "2026-11-01 10:20", "NGCB:2222", "DPBK:3333", file="mule.pdf", device="bank_NGCB",
          dir="DR", owner_key="NGCB:2222", owner_name="MULE ONE")
    k.add("TXN", "2026-11-01 10:22", "DPBK:3333", "NGCB:2222", file="mule2.pdf", device="bank_DPBK",
          dir="CR", owner_key="DPBK:3333", owner_name="MULE TWO")
    fs = k.run("PAT-SHARED-CONTACT")
    assert len(fs) == 1 and fs[0]["title"].startswith("Shared contact: Mule One (NGCB:2222)")


def test_a_contact_of_only_one_record_owner_is_not_shared():
    k = Kit()
    background(k)
    assert k.run("PAT-SHARED-CONTACT") == []
