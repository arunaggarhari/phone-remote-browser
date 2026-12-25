#!/usr/bin/env bash
# One-time setup: venv, Python packages, scrcpy-server, token, .env
set -euo pipefail
cd "$(dirname "$0")"

SCRCPY_VERSION="3.3.4"
SCRCPY_URL="https://github.com/Genymobile/scrcpy/releases/download/v${SCRCPY_VERSION}/scrcpy-server-v${SCRCPY_VERSION}"
SCRCPY_SHA256="8588238c9a5a00aa542906b6ec7e6d5541d9ffb9b5d0f6e1bc0e365e2303079e"

command -v python3 >/dev/null || { echo "python3 not found. Install Python 3.10+ first."; exit 1; }
if ! command -v adb >/dev/null; then
  echo "WARNING: adb not found."
  echo "  Ubuntu/Debian: sudo apt install adb"
  echo "  macOS:         brew install android-platform-tools"
fi

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt

if [ ! -f scrcpy-server.jar ]; then
  echo "Downloading scrcpy-server v${SCRCPY_VERSION} from Genymobile..."
  curl -fL "$SCRCPY_URL" -o scrcpy-server.jar.tmp
  if command -v sha256sum >/dev/null; then
    echo "${SCRCPY_SHA256}  scrcpy-server.jar.tmp" | sha256sum -c -
  else
    echo "${SCRCPY_SHA256}  scrcpy-server.jar.tmp" | shasum -a 256 -c -
  fi
  mv scrcpy-server.jar.tmp scrcpy-server.jar
fi

TOKEN_FILE="${TOKEN_FILE:-$HOME/.phone-remote-token}"
if [ ! -s "$TOKEN_FILE" ]; then
  python3 -c "import secrets; print(secrets.token_urlsafe(24))" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  echo "Created your private token: $TOKEN_FILE"
fi

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "Created .env - edit PHONE_ADB in it before running."
fi

echo
echo "Setup done. Next:"
echo "  1. Connect the phone:  adb pair / adb connect / adb devices"
echo "  2. Edit .env and set PHONE_ADB=IP:PORT (empty for USB)"
echo "  3. Run:                ./run.sh"
