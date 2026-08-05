$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    throw "Missing .venv; install requirements first."
}

Set-Location $Root
$BundledSvnBin = Join-Path $Root "vendor\sliksvn-1.14.5\portable\PFiles\bin"
if (Test-Path (Join-Path $BundledSvnBin "svn.exe")) {
    $env:PATH = "$BundledSvnBin;$env:PATH"
}

& $Python -m ruff check app tests
if ($LASTEXITCODE -ne 0) { throw "Ruff failed." }
& $Python -m pytest
if ($LASTEXITCODE -ne 0) { throw "Pytest failed." }

Push-Location (Join-Path $Root "frontend")
try {
    npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw "Frontend typecheck failed." }
    npm run test
    if ($LASTEXITCODE -ne 0) { throw "Frontend unit tests failed." }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
    npm run test:e2e
    if ($LASTEXITCODE -ne 0) { throw "End-to-end tests failed." }
}
finally {
    Pop-Location
}

Write-Host "All verification passed." -ForegroundColor Green
