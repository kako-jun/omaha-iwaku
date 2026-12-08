# Nightly EDINET run on Windows: fetch -> extract -> screen. Keep this file ASCII only
# (Windows PowerShell 5.1 reads a BOM-less file as the ANSI code page).
# Exit code: 0 = result written, 2 = data incomplete (no passed.csv), 1 = failure.
param([string]$AsOf = (Get-Date).AddDays(-1).ToString('yyyy-MM-dd'))

$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
# never wait for a passphrase or password prompt
$env:GIT_SSH_COMMAND = 'ssh -o BatchMode=yes'
$env:GIT_TERMINAL_PROMPT = '0'
$logDir = Join-Path $repo '.cache\edinet\logs'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ((Get-Date).ToString('yyyy-MM-dd_HHmmss') + '.log')

function Invoke-Step([string]$line) {
    Add-Content -Path $log -Value "== $((Get-Date).ToString('HH:mm:ss')) $line"
    cmd /c "$line >> $log 2>&1"
    $code = $LASTEXITCODE
    Add-Content -Path $log -Value "== $((Get-Date).ToString('HH:mm:ss')) exit $code"
    return $code
}

Invoke-Step 'git pull --ff-only' | Out-Null
$fetch = Invoke-Step "uv run python scripts\edinet_fetch.py fetch --as-of $AsOf"
$extract = Invoke-Step "uv run python scripts\edinet_fetch.py extract --as-of $AsOf"
if ($extract -ne 0) { exit $extract }
$screen = Invoke-Step "uv run python scripts\japan_screen.py --records .cache\edinet\records-$AsOf.jsonl --as-of $AsOf"
if ($fetch -ne 0) { exit $fetch }
exit $screen
