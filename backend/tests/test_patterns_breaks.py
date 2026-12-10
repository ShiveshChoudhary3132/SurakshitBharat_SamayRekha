"""PAT-SILENCE, PAT-BURST, PAT-NEW-CONTACT: breaks measured against a source's own usual activity."""
from pattern_kit import Kit


def busy_phone(k, days, hours=range(9, 21), skip=()):
    """Two messages every hour 09:00-20:59 on each day; `skip` = (day, hour) pairs left empty."""
    for d in days:
        for h in hours:
            if (d, h) in skip:
                continue
            for m in (5, 35):
                k.add("MESSAGE", f"2026-11-{d:02d} {h:02d}:{m:02d}", "Owner", f"Friend{h % 3}", file="chat.txt")


def test_a_busy_phone_going_quiet_in_its_busy_hours_is_a_silence():
    k = Kit()
    busy_phone(k, [1, 2, 3, 4, 5], skip={(4, h) for h in range(12, 17)})
    fs = k.run("PAT-SILENCE")
    assert len(fs) == 1
    assert "handset" in fs[0]["title"] and "04 Nov" in fs[0]["title"]
    assert len(k.cited(fs[0]["id"])) == 2  # last record before, first after


def test_overnight_quiet_is_not_a_silence():
    k = Kit()
    busy_phone(k, [1, 2, 3, 4, 5])  # quiet every night from 21:00 to 09:00: that is its usual
    assert k.run("PAT-SILENCE") == []


def test_silence_needs_enough_history():
    k = Kit()
    busy_phone(k, [1, 2], skip={(2, h) for h in range(12, 17)})
    assert k.run("PAT-SILENCE") == []


def test_a_burst_far_above_the_usual_hour_is_flagged_once():
    k = Kit()
    busy_phone(k, [1, 2, 3, 4, 5])
    for m in range(0, 50, 4):  # 13 extra messages between 15:00 and 15:48 on the 3rd
        k.add("MESSAGE", f"2026-11-03 15:{m:02d}", "Owner", "Friend1", file="chat.txt")
    fs = k.run("PAT-BURST")
    assert len(fs) == 1 and "03 Nov 15:" in fs[0]["title"]


def test_steady_activity_has_no_burst():
    k = Kit()
    busy_phone(k, [1, 2, 3, 4, 5])
    assert k.run("PAT-BURST") == []


def test_a_late_new_party_who_becomes_central_is_a_new_contact():
    k = Kit()
    busy_phone(k, [1, 2, 3])
    for i in range(10):
        k.add("MESSAGE", f"2026-11-05 10:{i * 3:02d}", "Stranger", "Owner", file="chat.txt")
    fs = k.run("PAT-NEW-CONTACT")
    assert len(fs) == 1 and fs[0]["title"].startswith("New contact: Stranger")


def test_a_party_there_from_the_start_is_not_new():
    k = Kit()
    k.add("MESSAGE", "2026-11-01 09:00", "Stranger", "Owner", file="chat.txt")
    busy_phone(k, [1, 2, 3])
    for i in range(10):
        k.add("MESSAGE", f"2026-11-05 10:{i * 3:02d}", "Stranger", "Owner", file="chat.txt")
    assert k.run("PAT-NEW-CONTACT") == []
