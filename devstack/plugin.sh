#!/usr/bin/env bash

VMQ_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

function install_vmq {
    python3 -m venv "$VMQ_DIR/.venv"

    "$VMQ_DIR/.venv/bin/python" -m pip install \
        -r "$VMQ_DIR/requirements.txt"
}

if is_service_enabled vm-quarantine; then

    if [[ "$1" == "stack" && "$2" == "pre-install" ]]; then
        die $LINENO "VM Quarantine: integrazione ancora in sviluppo"

    elif [[ "$1" == "stack" && "$2" == "install" ]]; then
        echo_summary "Installing VM Quarantine"
        install_vmq

    fi

fi
