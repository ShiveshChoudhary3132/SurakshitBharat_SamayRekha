# Data provenance

Every file under `data/` is **synthetic**. It is produced by `data/gen/generate_case.py`
from a fixed seed (`20261207`) and is byte-identical on every run.

- No real persons, phone numbers, account numbers, IMEIs, credentials or case material.
  Names are invented; account and reference numbers are random or masked (`XXXX`).
- Case `SBIC/2026/DEMO-01` is a fictional investment-fraud scenario written for the
  Surakshit Bharat Innovation Challenge demo.
- Defects (clock skew, timezone omissions, a reordered reply, etc.) are planted on purpose
  and catalogued in `ground_truth.json` so the tool can be scored against them.
- Bank statements (`statement_*.pdf`) come from three invented banks with invented bank codes
  (CUBK, NGCB, DPBK, ORBK, PLMB, KVRB). They are not real IFSC prefixes in use for these names.
  Account numbers, UPI/IMPS/NEFT reference numbers and balances are invented. The victim
  statement's page 2 simulates an OCR text layer (O/0 and l/1 confusions and one misread
  balance digit). `sms_inbox.csv` holds the matching bank SMS, timed on the handset clock.

## Control case
`python data/gen/generate_case.py --control` writes `data/case_CONTROL-01`: the same fictional
story, seed and clock skews, with every planted defect removed. It is used only by `make eval`, to
measure the false-alarm rate. It is equally synthetic and deterministic, and generating it leaves
the demo case byte-identical.

## Seizure memo
`seizure_memo.pdf` is rendered by `data/gen/memogen.py`: one A4 page at 200 dpi, grey speckle, a
0.35° tilt and a slight blur, saved as an image-only PDF with fixed dates (byte-identical on
re-run). The text is bilingual (Hindi labels, English values) and drawn with Nirmala UI. Police
station, officers, witnesses, FIR number and TAC are invented. In the demo copy, digits 10 and 11
of IMEI 1 are swapped, so its Luhn check fails. The control copy is correct.
