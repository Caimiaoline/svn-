param(
    [switch]$SkipVerify
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Root ".venv\Scripts\python.exe"

Set-Location $Root

& $Python "scripts\prepare_svn.py"
if ($LASTEXITCODE -ne 0) { throw "Bundled SVN preparation failed." }

if (-not $SkipVerify) {
    & (Join-Path $Root "scripts\verify.ps1")
}

& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --onedir `
    --name "svn-tool" `
    --add-data "frontend\dist;frontend\dist" `
    --add-data "app\prompts;app\prompts" `
    --add-data "vendor\tortoisesvn-cli;tools\tortoisesvn-cli" `
    --add-data "vendor\sliksvn-1.14.5\portable\PFiles;tools\sliksvn-1.14.5" `
    --collect-all "pywinauto" `
    "run_server.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

Copy-Item "README.md" "dist\svn-tool\README.md" -Force
Copy-Item "docs\user-guide.md" "dist\svn-tool\使用指南.md" -Force
Write-Host "发布包已生成：dist\svn-tool" -ForegroundColor Green
