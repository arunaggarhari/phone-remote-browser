# One-time Windows setup: venv, Python packages, scrcpy-server, token, .env
# Run from PowerShell in this folder:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$ScrcpyVersion = "3.3.4"
$ScrcpyUrl = "https://github.com/Genymobile/scrcpy/releases/download/v$ScrcpyVersion/scrcpy-server-v$ScrcpyVersion"
$ScrcpySha256 = "8588238c9a5a00aa542906b6ec7e6d5541d9ffb9b5d0f6e1bc0e365e2303079e"

$PythonCmd = $null
$PythonArgs = @()
if (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonCmd = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonCmd = "py"
    $PythonArgs = @("-3")
} else {
    Write-Host "Python not found. Install Python 3.12 from https://www.python.org/downloads/"
    Write-Host "During install, tick 'Add python.exe to PATH'."
    exit 1
}

if (-not (Get-Command adb -ErrorAction SilentlyContinue)) {
    Write-Host "WARNING: adb not found."
    Write-Host "Download platform-tools from https://developer.android.com/tools/releases/platform-tools"
    Write-Host "Unzip it, then either add that folder to PATH or set ADB_BIN in .env,"
    Write-Host "for example ADB_BIN=C:\platform-tools\adb.exe"
}

if (-not (Test-Path ".venv")) {
    & $PythonCmd @PythonArgs -m venv .venv
}
$VenvPython = ".\.venv\Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip | Out-Null
& $VenvPython -m pip install -r requirements.txt

if (-not (Test-Path "scrcpy-server.jar")) {
    Write-Host "Downloading scrcpy-server v$ScrcpyVersion from Genymobile..."
    Invoke-WebRequest -Uri $ScrcpyUrl -OutFile "scrcpy-server.jar.tmp"
    $Hash = (Get-FileHash "scrcpy-server.jar.tmp" -Algorithm SHA256).Hash.ToLower()
    if ($Hash -ne $ScrcpySha256) {
        Remove-Item "scrcpy-server.jar.tmp"
        throw "scrcpy-server download hash mismatch. Setup stopped."
    }
    Move-Item "scrcpy-server.jar.tmp" "scrcpy-server.jar"
}

$TokenFile = Join-Path $HOME ".phone-remote-token"
if (-not (Test-Path $TokenFile)) {
    $Token = & $VenvPython -c "import secrets; print(secrets.token_urlsafe(24))"
    Set-Content -Path $TokenFile -Value $Token.Trim() -NoNewline -Encoding ascii
    Write-Host "Created your private token: $TokenFile"
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env - edit PHONE_ADB in it before running."
}

Write-Host ""
Write-Host "Setup done. Next:"
Write-Host "  1. Connect the phone:  adb pair / adb connect / adb devices"
Write-Host "  2. Edit .env and set PHONE_ADB=IP:PORT (empty for USB)"
Write-Host "  3. Run:                powershell -ExecutionPolicy Bypass -File .\run.ps1"
