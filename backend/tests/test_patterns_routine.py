"""PAT-ROUTINE: same activity, same time of day, many days."""
from pattern_kit import Kit


def nightly_calls(k, days, hour="22:10", other="5550000001"):
    for d in days:
        k.add("CALL", f"2026-11-{d:02d} {hour}", "5550000009", other, file="cdr.csv", device="telco_A")


def test_calls_at_the_same_time_most_nights_are_a_routine():
    k = Kit()
    nightly_calls(k, [1, 2, 3, 5, 6])
    k.add("CALL", "2026-11-04 09:00", "5550000009", "5550000001", file="cdr.csv", device="telco_A")  # off-routine
    fs = k.run("PAT-ROUTINE")
    assert len(fs) == 1
    f = fs[0]
    assert f["status"] == "REVIEW" and "calls between" in f["title"] and "5 of 6 days" in f["title"]
    assert "22:10" in f["title"]
    assert len(k.cited(f["id"])) == 5  # the five routine calls, not the morning one


def test_too_few_days_or_scattered_times_are_not_a_routine():
    k = Kit()
    nightly_calls(k, [1, 2])  # two days only
    for d, h in [(3, "08:00"), (4, "13:00"), (5, "19:00"), (6, "23:30")]:
        k.add("CALL", f"2026-11-{d:02d} {h}", "5550000009", "5550000002", file="cdr.csv", device="telco_A")
    assert k.run("PAT-ROUTINE") == []


def test_a_routine_across_midnight_counts_as_one_night():
    k = Kit()
    for d, h in [(1, "23:50"), (3, "00:10"), (3, "23:55"), (5, "00:05")]:
        k.add("CALL", f"2026-11-{d:02d} {h}", "5550000009", "5550000001", file="cdr.csv", device="telco_A")
    fs = k.run("PAT-ROUTINE")
    assert len(fs) == 1 and "23:50" in fs[0]["title"]


def test_events_with_uncertain_times_are_left_out():
    k = Kit()
    for d in [1, 2, 3, 4]:  # clock offset unknown: each time is ±1 h wide
        k.add("CALL", f"2026-11-{d:02d} 22:10", "5550000009", "5550000001", file="cdr.csv", device="telco_A",
              width_s=7200)
    assert k.run("PAT-ROUTINE") == []


def test_cctv_channel_routine():
    k = Kit()
    for d in [1, 2, 3, 4]:
        k.add("DVR_MOTION", f"2026-11-{d:02d} 19:3{d}", "CH03", file="dvr.log", device="dvr", channel="CH03")
    fs = k.run("PAT-ROUTINE")
    assert len(fs) == 1 and "CCTV motion on channel CH03" in fs[0]["title"]
