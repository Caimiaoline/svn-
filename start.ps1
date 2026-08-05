param(
    [string]$ScanRoot = "",
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 18765
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    throw "未找到虚拟环境，请先执行：python -m venv .venv"
}

if ($ScanRoot) {
    $ResolvedScanRoot = (Resolve-Path $ScanRoot).Path
    if (-not (Test-Path $ResolvedScanRoot -PathType Container)) {
        throw "扫描目录不存在：$ResolvedScanRoot"
    }
    $env:SVN_SCAN_ROOT = $ResolvedScanRoot
    Write-Host "SVN 扫描目录：$ResolvedScanRoot"
}
else {
    Remove-Item Env:SVN_SCAN_ROOT -ErrorAction SilentlyContinue
    Write-Host "SVN 扫描目录：全部本地固定磁盘"
}

$env:SVN_HOST = $HostAddress
$env:SVN_PORT = "$Port"
Set-Location $ProjectRoot

Write-Host "访问地址：http://${HostAddress}:$Port"
& $Python (Join-Path $ProjectRoot "run_server.py")
