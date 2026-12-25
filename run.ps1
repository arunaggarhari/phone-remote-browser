# Run Phone Remote Browser on Windows.
#   powershell -ExecutionPolicy Bypass -File .\run.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (Test-Path ".env") {
    foreach ($Line in Get-Content ".env") {
        $Trimmed = $Line.Trim()
        if (-not $Trimmed -or $Trimmed.StartsWith("#")) { continue }
        $Parts = $Trimmed -split "=", 2
        if ($Parts.Count -eq 2) {
            [Environment]::SetEnvironmentVariable($Parts[0].Trim(), $Parts[1].Trim(), "Process")
        }
    }
}

$HostName = $env:HOST
if (-not $HostName) { $HostName = "127.0.0.1" }
$Port = $env:PORT
if (-not $Port) { $Port = "8917" }

$Token = $env:TOKEN
if (-not $Token) {
    $TokenFile = $env:TOKEN_FILE
    if (-not $TokenFile) { $TokenFile = "~/.phone-remote-token" }
    $TokenFile = $TokenFile.Replace("~", $HOME)
    if (Test-Path $TokenFile) {
        $Token = (Get-Content $TokenFile -Raw).Trim()
    }
}
if ($Token) {
    Write-Host "Your private link (do not share it):"
    Write-Host "  http://${HostName}:${Port}/?t=$Token"
}

& ".\.venv\Scripts\python.exe" phone_remote.py
