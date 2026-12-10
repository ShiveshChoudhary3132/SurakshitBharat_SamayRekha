"""PAT-PHRASE and PAT-TEMPLATE: scam-script wording, copy-paste messages."""
from pattern_kit import Kit


def test_kyc_and_returns_wording_by_one_sender_is_reported_per_category():
    k = Kit()
    k.add("MESSAGE", "2026-11-01 10:00", "Agent", "Victim", file="chat.txt", text="Our plan gives 18% in 21 days. Limited slots!")
    k.add("MESSAGE", "2026-11-01 10:05", "Agent", "Victim", file="chat.txt", text="Bonus window closes, today only")
    k.add("MESSAGE", "2026-11-01 10:10", "Agent", "Victim", file="chat.txt", text="Please finish the KYC upload")
    k.add("MESSAGE", "2026-11-01 10:12", "Victim", "Agent", file="chat.txt", text="ok, what is KYC?")
    fs = k.run("PAT-PHRASE")
    assert [f["title"] for f in fs] == ["Scam-script wording (promised returns or bonus): Agent, 2 messages"]


def test_ordinary_chat_and_bank_alerts_do_not_match():
    k = Kit()
    for i in range(4):
        k.add("MESSAGE", f"2026-11-01 10:0{i}", "A", "B", file="chat.txt",
              text=["see you at the market", "bring the bags please", "running late, sorry", "ok done"][i])
        k.add("SMS", f"2026-11-01 11:0{i}", "AD-BANK", None, file="sms.csv",
              text="Rs.500 debited. OTP 1234 never share. Account blocked if misused", bank_sms={"amount_paise": 50000})
    assert k.run("PAT-PHRASE") == [] and k.run("PAT-TEMPLATE") == []


def test_the_same_long_message_with_different_amounts_is_a_template():
    k = Kit()
    for i, amt in enumerate([5000, 12000, 7500]):
        k.add("MESSAGE", f"2026-11-0{i + 1} 10:00", "Agent", f"Victim{i}", file="chat.txt",
              text=f"Dear customer your refund of Rs {amt} is pending, reply YES to receive")
    fs = k.run("PAT-TEMPLATE")
    assert len(fs) == 1 and fs[0]["title"].startswith("Same message ×3 from Agent")
