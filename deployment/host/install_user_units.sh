#!/usr/bin/env bash
set -euo pipefail

VMQ_DIR="${1:?Percorso plugin richiesto}"
DEVSTACK_DIR="${2:?Percorso DevStack richiesto}"
UNIT_DIR="${3:-$HOME/.config/systemd/user}"

TEMPLATE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/systemd"

for path in "$VMQ_DIR" "$DEVSTACK_DIR"; do
    if [[ ! "$path" =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
        echo "Percorso non valido: $path" >&2
        exit 1
    fi
done

mkdir -p "$UNIT_DIR"

for template in "$TEMPLATE_DIR"/*.service; do
    filename="$(basename "$template")"

    sed \
        -e "s|@VMQ_DIR@|$VMQ_DIR|g" \
        -e "s|@DEVSTACK_DIR@|$DEVSTACK_DIR|g" \
        "$template" > "$UNIT_DIR/$filename"

    chmod 644 "$UNIT_DIR/$filename"

    echo "Configurato: $filename"
done

echo "VM Quarantine: configurazione servizi completata"
