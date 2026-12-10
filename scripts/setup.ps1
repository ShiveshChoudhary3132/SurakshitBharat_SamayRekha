# One-time setup (needs network once; the demo itself runs offline afterwards).
$root = Split-Path -Parent $PSScriptRoot
py -3.12 -m venv "$root\.venv"
& "$root\.venv\Scripts\python.exe" -m pip install -r "$root\backend\requirements.txt"
Set-Location "$root\frontend"; $env:NEXT_TELEMETRY_DISABLED = "1"; npm install --no-audit --no-fund
& "$root\.venv\Scripts\python.exe" "$root\data\gen\generate_case.py"
& "$root\.venv\Scripts\python.exe" "$root\data\gen\generate_case.py" --control
