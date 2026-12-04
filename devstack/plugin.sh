#!/usr/bin/env bash

VMQ_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Permette di gestire i servizi systemd utilizzando
# l'utente dedicato al monitoraggio.
function vmq_userctl {
    local uid
    uid="$(id -u "$VMQ_RUNTIME_USER")"

    sudo -n -H -u "$VMQ_RUNTIME_USER" env \
        XDG_RUNTIME_DIR="/run/user/$uid" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
        systemctl --user "$@"
}

# Verifica i requisiti necessari per l'installazione del plugin,
# controllando l'utente dedicato, la disponibilità di Horizon
# e installando i pacchetti necessari.
function vmq_pre_install {
    echo_summary "VM Quarantine: checking prerequisites"

    getent passwd "$VMQ_RUNTIME_USER" >/dev/null ||
        die $LINENO "VMQ_RUNTIME_USER non valido"

    [[ "$VMQ_RUNTIME_USER" != "root" &&
       "$VMQ_RUNTIME_USER" != "stack" ]] ||
        die $LINENO "Utilizzare un utente monitor separato"

    is_service_enabled horizon ||
        die $LINENO "Horizon richiesto"

    install_package python3-venv openssh-client
}

# Crea l'ambiente virtuale Python, installa le dipendenze,
# crea le directory necessarie e installa il gestore privilegiato.
function vmq_install {
    echo_summary "VM Quarantine: installing dependencies"

    python3 -m venv "$VMQ_DIR/.venv"

    "$VMQ_DIR/.venv/bin/python" -m pip install \
        -r "$VMQ_DIR/requirements.txt"

    sudo -n bash \
        "$VMQ_DIR/deployment/host/install_directories.sh" \
        "$VMQ_RUNTIME_USER" --apply

    sudo -n bash \
        "$VMQ_DIR/deployment/host/install_manager.sh" \
        --apply
}

# Crea la directory per lo stato delle notifiche,
# configura i servizi systemd e integra il plugin in Horizon.
function vmq_configure {
    echo_summary "VM Quarantine: configuring services and Horizon"

    sudo -n install -d \
        -o "$VMQ_RUNTIME_USER" \
        -g "$(id -gn "$VMQ_RUNTIME_USER")" \
        -m 700 "$VMQ_DIR/state"

    sudo -n -H -u "$VMQ_RUNTIME_USER" bash \
        "$VMQ_DIR/deployment/host/install_user_units.sh" \
        "$VMQ_DIR" "$TOP_DIR"

    bash "$VMQ_DIR/deployment/host/install_horizon.sh" \
        "${HORIZON_DIR:-$DEST/horizon}" --apply
}

# Avvia i servizi Agent e Control e riavvia Apache.
# Mantiene il Monitor disattivato fino alla configurazione
# della macchina virtuale da monitorare.
function vmq_start {
    echo_summary "VM Quarantine: starting support services"

    local uid
    uid="$(id -u "$VMQ_RUNTIME_USER")"

    sudo -n loginctl enable-linger "$VMQ_RUNTIME_USER"
    sudo -n systemctl start "user@$uid.service"

    vmq_userctl daemon-reload

    vmq_userctl stop vm-quarantine-monitor.service
    vmq_userctl disable vm-quarantine-monitor.service

    vmq_userctl enable --now \
        vm-quarantine-agent.service \
        vm-quarantine-control.service

    sudo -n systemctl restart apache2

    echo_summary "VM Quarantine: host installation completed"
    echo_summary "VM Quarantine: target setup required before monitoring"
}

# Arresta i servizi Agent, Monitor e Control
# durante la disattivazione di OpenStack.
function vmq_stop {
    echo_summary "VM Quarantine: stopping services"

    vmq_userctl stop \
        vm-quarantine-monitor.service \
        vm-quarantine-control.service \
        vm-quarantine-agent.service || true
}

# Disabilita i servizi systemd e rimuove i collegamenti
# del plugin con Horizon, preservando i backup dei Security Group.
function vmq_clean {
    echo_summary "VM Quarantine: cleaning integration"

    vmq_userctl disable \
        vm-quarantine-monitor.service \
        vm-quarantine-control.service \
        vm-quarantine-agent.service || true

    local horizon="${HORIZON_DIR:-$DEST/horizon}"

    local panel="$horizon/openstack_dashboard/dashboards/project/vm_quarantine"

    local enabled="$horizon/openstack_dashboard/local/enabled/_2500_project_vm_quarantine_panel.py"

    if [[ -L "$panel" ]] &&
       [[ "$(readlink "$panel")" == "$VMQ_DIR/integrations/horizon/vm_quarantine" ]]; then
        rm "$panel"
    fi

    if [[ -L "$enabled" ]] &&
       [[ "$(readlink "$enabled")" == "$VMQ_DIR/integrations/horizon/_2500_project_vm_quarantine_panel.py" ]]; then
        rm "$enabled"
    fi

    echo_summary "VM Quarantine: protected backups preserved"
}

if is_service_enabled vm-quarantine; then

    if [[ "$1" == "stack" && "$2" == "pre-install" ]]; then
        vmq_pre_install

    elif [[ "$1" == "stack" && "$2" == "install" ]]; then
        vmq_install

    elif [[ "$1" == "stack" && "$2" == "post-config" ]]; then
        vmq_configure

    elif [[ "$1" == "stack" && "$2" == "extra" ]]; then
        vmq_start

    elif [[ "$1" == "unstack" ]]; then
        vmq_stop

    elif [[ "$1" == "clean" ]]; then
        vmq_clean
    fi

fi
