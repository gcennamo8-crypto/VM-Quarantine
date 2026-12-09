#!/bin/bash
# Interrompe l'esecuzione in caso di errori o variabili non definite.
set -euo pipefail
# Verifica che venga passato un solo argomento.
if [[ "$#" -ne 1 ]]; then
    echo "Utilizzo: run_manager.sh status|quarantine|restore" >&2
    exit 2
fi
# Verifica che l'operazione richiesta sia tra quelle autorizzate.
case "$1" in
    status|quarantine|restore)
        ACTION="$1"
        ;;
    *)
        echo "Operazione non autorizzata" >&2
        exit 2
        ;;
esac
# Verifica che lo script venga eseguito con privilegi di root.
if [[ "$(id -u)" -ne 0 ]]; then
    echo "Esecuzione riservata a root" >&2
    exit 1
fi

# Limita la ricerca dei programmi alle directory standard di sistema.
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
# Rimuove le variabili che potrebbero alterare l'ambiente Python.
unset PYTHONPATH PYTHONHOME
# Carica le credenziali necessarie per autenticarsi su OpenStack.
source /etc/vm-quarantine/openstack.env
# Avvia il Quarantine Manager in modalità Python isolata,
# passando esclusivamente l'operazione precedentemente autorizzata.
exec /opt/vm-quarantine/venv/bin/python \
    -I /opt/vm-quarantine/quarantine_manager.py \
    "$ACTION"
