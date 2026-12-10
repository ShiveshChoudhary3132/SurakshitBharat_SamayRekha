# Windows equivalent of `make eval`: score the pipeline against the synthetic ground truth.
$root = Split-Path -Parent $PSScriptRoot
$py = "$root\.venv\Scripts\python.exe"
if (-not (Test-Path "$root\data\case_CONTROL-01\exhibits")) { & $py "$root\data\gen\generate_case.py" --control }
Set-Location "$root\backend"
& $py -m samay.evaluate --json "$root\var\eval\latest.json"
exit $LASTEXITCODE
