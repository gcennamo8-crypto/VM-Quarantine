#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST_DIR="/opt/vm-quarantine"
MODE="${1:---plan}"

case "$MODE" in
    --plan) ;;
    --apply)
        [[ "$EUID" -eq 0 ]] || exit 1
        ;;
    *) exit 1 ;;
esac

run() {
    printf '%q ' "$@"
    printf '\n'

    if [[ "$MODE" == "--apply" ]]; then
        "$@"
    fi
}

run install -d -o root -g root -m 700 "$DEST_DIR"

run install -o root -g root -m 700 \
    "$SOURCE_DIR/run_manager.sh" \
    "$DEST_DIR/run_manager.sh"

run install -o root -g root -m 600 \
    "$SOURCE_DIR/quarantine_manager.py" \
    "$DEST_DIR/quarantine_manager.py"

run python3 -m venv "$DEST_DIR/venv"

run "$DEST_DIR/venv/bin/python" -m pip \
    --isolated install openstacksdk==4.26.0

echo "VM Quarantine: manager - $MODE completato"
