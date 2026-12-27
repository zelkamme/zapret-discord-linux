#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Запусти с sudo: sudo ./install.sh" >&2
  exit 1
fi

for cmd in python3 nft curl tar ip; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Не найдена утилита: $cmd (установи через пакетный менеджер)" >&2
    exit 1
  fi
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/zapret_discord_setup.py" "$@"
