# Unix/macOS convenience targets. On Windows use scripts/*.ps1.
PY ?= .venv/bin/python

.PHONY: data test api ui eval
data:
	$(PY) data/gen/generate_case.py
	$(PY) data/gen/generate_case.py --control
test:
	cd backend && ../$(PY) -m pytest -q
api:
	$(PY) -m uvicorn samay.api.main:app --app-dir backend --port 8000
ui:
	cd frontend && NEXT_TELEMETRY_DISABLED=1 npm run dev
eval:
	@test -d data/case_CONTROL-01/exhibits || $(PY) data/gen/generate_case.py --control
	cd backend && ../$(PY) -m samay.evaluate --json ../var/eval/latest.json
