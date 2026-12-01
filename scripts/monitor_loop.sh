#!/usr/bin/env bash

set -e

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$BASE_DIR" || exit 1

# Caricamento credenziali OpenStack
source "${VMQ_DEVSTACK_DIR:-/opt/stack/devstack}/openrc" demo demo

# SSH Agent dedicato
SSH_AUTH_SOCK="$(
    PYTHONPATH="$BASE_DIR/src" "$BASE_DIR/.venv/bin/python" -c     'from target_config import load_target; print(load_target()["ssh_auth_sock"])'
)"
export SSH_AUTH_SOCK

echo "[VM QUARANTINE] Monitoraggio avviato"

while true; do
    echo "========== NUOVO CONTROLLO =========="
    date -u

    case "${VMQ_MODE:-dry-run}" in
        real)
            "$BASE_DIR/.venv/bin/python" \
                src/compliance_controller.py \
                --fetch --notify --apply-quarantine || \
                echo "[VM QUARANTINE] Controllo reale non riuscito"
            ;;
        dry-run)
            "$BASE_DIR/.venv/bin/python" \
                src/compliance_controller.py --fetch --notify || \
                echo "[VM QUARANTINE] Controllo DRY RUN non riuscito"
            ;;
        *)
            echo "[VM QUARANTINE] VMQ_MODE non valida" >&2
            exit 1
            ;;
    esac

    echo "[VM QUARANTINE] Prossimo controllo dopo 60 secondi"
    sleep 60
done
