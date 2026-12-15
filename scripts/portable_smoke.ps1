# Try a portable TAW zip like a new user on Windows (the macOS and Linux twin is
# portable_smoke.sh): unzip it in an empty folder, with an empty home, then check the
# version, the environment check, the heavy parts, HTTPS, the web page and one task run
# end to end against a model that cannot be reached. No API key, no cost.
#
#   pwsh scripts/portable_smoke.ps1 build/portable/taw-0.1.0-windows-x64.zip
param([Parameter(Mandatory)] [string] $Zip)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false  # exit codes are checked by hand below

$zipPath = (Resolve-Path $Zip).Path
$here = Join-Path ([IO.Path]::GetTempPath()) ("taw-smoke-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $here | Out-Null
Expand-Archive -Path $zipPath -DestinationPath $here
$env:USERPROFILE = Join-Path $here "home"
$env:HOME = $env:USERPROFILE
New-Item -ItemType Directory -Path $env:USERPROFILE, (Join-Path $here "proj") | Out-Null
$taw = Join-Path $here "taw\taw.cmd"
$python = Join-Path $here "taw\python\python.exe"
Set-Location (Join-Path $here "proj")
Set-Content -Path stock.txt -Value "apples 3`npears 5" -Encoding utf8

function Step($name) { Write-Host "`n== $name" }
function Fail($what) { Write-Host "FAILED: $what"; exit 1 }

Step "version"
$said = & $taw version
$said
if ($LASTEXITCODE -ne 0 -or -not ($said -match "^taw ")) { Fail "taw version" }

Step "environment check (exits 2 here: no model is set up)"
$doctor = & $taw doctor 2>&1 | Out-String
$doctor
if (-not ($doctor -match "Python")) { Fail "taw doctor" }

Step "heavy parts and HTTPS"
& $python -I -c "import faiss, numpy, fastapi, prompt_toolkit, mcp; print('imports: ok')"
if ($LASTEXITCODE -ne 0) { Fail "imports" }
& $python -I -c "import httpx; code = httpx.get('https://pypi.org/simple/taw/', timeout=30).status_code; print('https:', code); assert code in (200, 404), code"
if ($LASTEXITCODE -ne 0) { Fail "https" }

$env:TAW_PROVIDER_BASE_URL = "http://127.0.0.1:9/v1"
$env:TAW_API_KEY = "placeholder"
$env:TAW_MODEL = "placeholder"
$env:TAW_API_PORT = "8765"

Step "web page"
$server = Start-Process -FilePath $taw -ArgumentList "serve" -PassThru -NoNewWindow `
  -RedirectStandardOutput serve.log -RedirectStandardError serve.err
$code = 0
foreach ($i in 1..120) {
  try {
    $page = Invoke-WebRequest -Uri "http://127.0.0.1:8765/" -UseBasicParsing -NoProxy -TimeoutSec 5
    $code = $page.StatusCode
    if ($code -eq 200) { break }
  } catch { Start-Sleep -Seconds 1 }
}
& taskkill /F /T /PID $server.Id | Out-Null
"HTTP $code"
if ($code -ne 200) { Get-Content serve.log, serve.err; Fail "web page" }
if (-not ($page.Content -match "<title>TAW")) { Fail "web page title" }

Step "one task, model unreachable (about a minute of retries)"
$task = & $taw -p "How many fruits are in stock.txt?" 2>&1 | Out-String
$task
if ($LASTEXITCODE -eq 0) { Fail "the task should fail without a model" }
if ($task -match "Traceback") { Fail "a crash instead of a clear error" }
if (-not ($task -match "Provider error")) { Fail "no provider error" }

Write-Host "`nall checks passed"
exit 0  # the last program run failed on purpose (no model): that is not this script's result
