# Starts the API (:8000) and UI (:3000) locally. No network access needed.
$root = Split-Path -Parent $PSScriptRoot
$env:NEXT_TELEMETRY_DISABLED = "1"
if (-not (Test-Path "$root\data\case_DEMO-01\exhibits")) { & "$root\.venv\Scripts\python.exe" "$root\data\gen\generate_case.py" }
Start-Process -NoNewWindow "$root\.venv\Scripts\python.exe" -ArgumentList "-m","uvicorn","samay.api.main:app","--app-dir","$root\backend","--host","127.0.0.1","--port","8000"
Set-Location "$root\frontend"; npm run dev
