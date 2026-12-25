#!/data/data/com.termux/files/usr/bin/bash
# Phone-to-phone host setup inside Termux on an Android phone.
# This phone runs the server and controls ANOTHER Android phone over
# wireless ADB (same Wi-Fi or Tailscale). Stream is the slower
# screencap fallback, about 2-5 fps. Tap and apps still work.
set -e
cd "$(dirname "$0")"

pkg update -y
pkg install -y python android-tools python-pillow curl

if [ ! -f .env ]; then
  cp .env.example .env
  cat >> .env <<'EOF'

# Termux phone-host defaults
ENABLE_DESKTOP=0
STREAM_MODE=screencap
HOST=127.0.0.1
EOF
  echo "Created .env - set PHONE_ADB to the OTHER phone IP:PORT"
fi

TOKEN_FILE="$HOME/.phone-remote-token"
if [ ! -s "$TOKEN_FILE" ]; then
  python -c "import secrets; print(secrets.token_urlsafe(24))" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  echo "Created your private token: $TOKEN_FILE"
fi

echo
echo "Next:"
echo "  1. Other phone: Wireless debugging ON, pair and connect:"
echo "       adb pair OTHER_IP:PAIR_PORT"
echo "       adb connect OTHER_IP:CONNECT_PORT"
echo "       adb devices"
echo "  2. Edit .env: PHONE_ADB=OTHER_IP:CONNECT_PORT"
echo "  3. Run: ./run-termux.sh"
echo "  4. Expose with Tailscale on this phone, or open the link on"
echo "     the same Wi-Fi. Keep Termux battery Unrestricted."
