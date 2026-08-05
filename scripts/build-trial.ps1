$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$CredentialModule = Join-Path $Root "app\_trial_credentials.py"
$ReleaseDirectory = Join-Path $Root "dist\svn-tool"
$BuildTimestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Archive = Join-Path $Root "dist\svn-tool-trial-$BuildTimestamp.zip"

function Get-TrialSetting {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Name,
        [string]$Default = ""
    )

    $value = [Environment]::GetEnvironmentVariable($Name, "Process")
    if ([string]::IsNullOrWhiteSpace($value)) {
        $value = [Environment]::GetEnvironmentVariable($Name, "User")
    }
    if ([string]::IsNullOrWhiteSpace($value)) {
        return $Default
    }
    return $value
}

$baseUrl = Get-TrialSetting "SVN_LLM_BASE_URL"
$apiKey = Get-TrialSetting "SVN_LLM_API_KEY"
$model = Get-TrialSetting "SVN_LLM_MODEL"
$chatModel = Get-TrialSetting "SVN_CHAT_MODEL" "DeepSeek-V4-Pro"
$advancedModel = Get-TrialSetting "SVN_CHAT_ADVANCED_MODEL" "gpt-5.6-sol"

if (
    [string]::IsNullOrWhiteSpace($baseUrl) -or
    [string]::IsNullOrWhiteSpace($apiKey) -or
    [string]::IsNullOrWhiteSpace($model)
) {
    throw "Missing SVN_LLM_BASE_URL, SVN_LLM_API_KEY, or SVN_LLM_MODEL."
}

& (Join-Path $Root ".venv\Scripts\python.exe") (Join-Path $Root "scripts\prepare_svn.py")
if ($LASTEXITCODE -ne 0) { throw "Bundled SVN preparation failed." }
& (Join-Path $Root "scripts\verify.ps1")

try {
    $content = @(
        "LLM_BASE_URL = $(ConvertTo-Json $baseUrl -Compress)"
        "LLM_API_KEY = $(ConvertTo-Json $apiKey -Compress)"
        "LLM_MODEL = $(ConvertTo-Json $model -Compress)"
        "CHAT_MODEL = $(ConvertTo-Json $chatModel -Compress)"
        "CHAT_ADVANCED_MODEL = $(ConvertTo-Json $advancedModel -Compress)"
        ""
    ) -join [Environment]::NewLine
    Set-Content -Path $CredentialModule -Value $content -Encoding UTF8

    & (Join-Path $Root "scripts\build.ps1") -SkipVerify

    if (Test-Path $Archive) {
        Remove-Item $Archive -Force
    }
    Compress-Archive -Path (Join-Path $ReleaseDirectory "*") -DestinationPath $Archive
}
finally {
    if (Test-Path $CredentialModule) {
        Remove-Item $CredentialModule -Force
    }
}

Write-Host "Ready-to-use trial package created: $Archive" -ForegroundColor Green
