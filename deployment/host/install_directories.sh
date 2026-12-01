#!/usr/bin/env bash
set -euo pipefail

RUNTIME_USER="${1:?Utente monitor richiesto}"
MODE="${2:---plan}"
RUNTIME_GROUP="$(id -gn "$RUNTIME_USER")"
HORIZON_GROUP="stack"

getent group "$HORIZON_GROUP" >/dev/null

run() {
    printf '%q ' "$@"
    printf '\n'

    if [[ "$MODE" == "--apply" ]]; then
        "$@"
    fi
}

case "$MODE" in
    --plan) ;;
    --apply)
        [[ "$EUID" -eq 0 ]] || exit 1
        ;;
    *) exit 1 ;;
esac

run install -d -o root -g root -m 700 /opt/vm-quarantine

run install -d -o root -g root -m 700 /etc/vm-quarantine

run install -d -o root -g root -m 700 /var/lib/vm-quarantine

run install -d -o "$RUNTIME_USER" -g "$HORIZON_GROUP" \
    -m 2750 /var/lib/vm-quarantine-reports

run install -d -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" \
    -m 750 /var/log/vm-quarantine

run install -d -o "$RUNTIME_USER" -g "$HORIZON_GROUP" \
    -m 2710 /run/vm-quarantine-control

if [[ "$MODE" == "--apply" ]]; then
    printf 'd /run/vm-quarantine-control 2710 %s %s -\n' \
        "$RUNTIME_USER" "$HORIZON_GROUP" \
        > /etc/tmpfiles.d/vm-quarantine-control.conf

    chmod 644 /etc/tmpfiles.d/vm-quarantine-control.conf
fi

echo "VM Quarantine: directory - $MODE completato"
