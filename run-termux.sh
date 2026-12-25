#!/data/data/com.termux/files/usr/bin/bash
set -e
cd "$(dirname "$0")"
if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi
TOKEN_FILE="${TOKEN_FILE:-$HOME/.phone-remote-token}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8917}"
if [ -s "$TOKEN_FILE" ] && [ -z "${TOKEN:-}" ]; then
  echo "Your private link (do not share it):"
  echo "  http://${HOST}:${PORT}/?t=$(cat "$TOKEN_FILE")"
fi
exec python phone_remote.py
