#!/usr/bin/env bash
set -euo pipefail

VMQ_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HORIZON_DIR="${1:?Percorso Horizon richiesto}"
MODE="${2:---plan}"

case "$MODE" in
    --plan|--apply) ;;
    *) exit 1 ;;
esac

link_component() {
    local source="$1"
    local destination="$2"

    [[ -e "$source" ]] || return 1
    [[ -d "$(dirname "$destination")" ]] || return 1

    echo "$source -> $destination"

    if [[ -L "$destination" ]] &&
       [[ "$(readlink -f "$destination")" == "$source" ]]; then
        echo "Collegamento già configurato"
        return 0
    fi

    if [[ -e "$destination" || -L "$destination" ]]; then
        echo "Destinazione già occupata: $destination" >&2
        return 1
    fi

    if [[ "$MODE" == "--apply" ]]; then
        ln -sT "$source" "$destination"
    fi
}

link_component \
    "$VMQ_DIR/integrations/horizon/vm_quarantine" \
    "$HORIZON_DIR/openstack_dashboard/dashboards/project/vm_quarantine"

link_component \
    "$VMQ_DIR/integrations/horizon/_2500_project_vm_quarantine_panel.py" \
    "$HORIZON_DIR/openstack_dashboard/local/enabled/_2500_project_vm_quarantine_panel.py"

echo "VM Quarantine: Horizon - $MODE completato"
