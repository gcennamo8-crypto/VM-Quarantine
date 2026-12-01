#!/bin/bash
set -euo pipefail

if [[ "$#" -ne 1 ]]; then
    echo "Utilizzo: run_manager.sh status|quarantine|restore" >&2
    exit 2
fi

case "$1" in
    status|quarantine|restore)
        ACTION="$1"
        ;;
    *)
        echo "Operazione non autorizzata" >&2
        exit 2
        ;;
esac

if [[ "$(id -u)" -ne 0 ]]; then
    echo "Esecuzione riservata a root" >&2
    exit 1
fi

# Ambiente pulito e credenziali protette
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME

source /etc/vm-quarantine/openstack.env

exec /opt/vm-quarantine/venv/bin/python \
    -I /opt/vm-quarantine/quarantine_manager.py \
    "$ACTION"
