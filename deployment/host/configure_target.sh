#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="$BASE_DIR/.venv/bin/python"
VM="${1:?Nome VM richiesto}"
RUNTIME_USER="${2:?Utente monitor richiesto}"
GROUP="${3:-quarantine-sg}"

TEMP_DIR="$(mktemp -d)"
CREDENTIAL_NAME="vmq-test-$(date +%s)-$$"
CREATED=0
KEEP=0
MODE="${4:---test}"
INSTALLED=()

case "$MODE" in
    --test) ;;
    --apply)
        sudo -n true
        for path in             /etc/vm-quarantine-target.json             /etc/vm-quarantine/openstack.env             /etc/sudoers.d/vm-quarantine-target
        do
            if sudo -n test -e "$path" ||
               sudo -n test -L "$path"; then
                echo "Configurazione gia presente: $path" >&2
                exit 1
            fi
        done
        ;;
    *) exit 2 ;;
esac

cleanup() {
    if [[ "$KEEP" == "0" ]]; then
        for path in "${INSTALLED[@]}"; do
            sudo -n rm -f -- "$path" ||
                echo "Attenzione: pulizia non riuscita: $path"
        done
    fi

    if [[ "$CREATED" == "1" && "$KEEP" == "0" ]]; then
        openstack application credential delete \
            "$CREDENTIAL_NAME" >/dev/null ||
            echo "Attenzione: credenziale temporanea da revocare"
    fi

    rm -rf "$TEMP_DIR"
}

trap cleanup EXIT

echo "=== RICONOSCIMENTO RISORSE ==="

"$PYTHON" "$BASE_DIR/deployment/host/generate_target.py" \
    --vm "$VM" \
    --runtime-user "$RUNTIME_USER" \
    --group "$GROUP" \
    > "$TEMP_DIR/target.json"

echo "=== GENERAZIONE SUDOERS ==="

python3 "$BASE_DIR/deployment/host/generate_sudoers.py" \
    < "$TEMP_DIR/target.json" \
    > "$TEMP_DIR/sudoers"

sudo visudo -cf "$TEMP_DIR/sudoers"

echo "=== CREAZIONE CREDENZIALE TEMPORANEA ==="

CREATED=1

openstack application credential create \
    --restricted \
    -f json "$CREDENTIAL_NAME" \
    > "$TEMP_DIR/credentials.json"

python3 "$BASE_DIR/deployment/host/generate_credentials.py" \
    < "$TEMP_DIR/credentials.json" \
    > "$TEMP_DIR/openstack.env"

echo "=== VERIFICA AUTENTICAZIONE KEYSTONE ==="

env -i HOME="$TEMP_DIR" PATH=/usr/bin:/bin \
    bash --noprofile --norc -c '
        set -e
        source "$1"
        exec "$2" "$3" --vm "$4" \
            --runtime-user "$5" --group "$6"
    ' _ \
    "$TEMP_DIR/openstack.env" \
    "$PYTHON" \
    "$BASE_DIR/deployment/host/generate_target.py" \
    "$VM" "$RUNTIME_USER" "$GROUP" \
    > "$TEMP_DIR/verified.json"

cmp "$TEMP_DIR/target.json" \
    "$TEMP_DIR/verified.json"

echo "VM Quarantine: autenticazione verificata"
echo "VM Quarantine: configurazione validata"

if [[ "$MODE" == "--apply" ]]; then
    echo "=== INSTALLAZIONE CONFIGURAZIONE ==="

    INSTALLED+=("/etc/vm-quarantine-target.json")
    sudo -n install -o root -g root -m 644         "$TEMP_DIR/target.json"         /etc/vm-quarantine-target.json

    INSTALLED+=("/etc/vm-quarantine/openstack.env")
    sudo -n install -o root -g root -m 600         "$TEMP_DIR/openstack.env"         /etc/vm-quarantine/openstack.env

    INSTALLED+=("/etc/sudoers.d/vm-quarantine-target")
    sudo -n install -o root -g root -m 440         "$TEMP_DIR/sudoers"         /etc/sudoers.d/vm-quarantine-target

    sudo -n visudo -c

    KEEP=1

    echo "VM Quarantine: configurazione installata"
fi
