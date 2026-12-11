# Registra il pannello VM Quarantine nell'interfaccia
# Horizon, all'interno del dashboard Project e del gruppo Compute.
PANEL = "vm_quarantine"

PANEL_DASHBOARD = "project"

PANEL_GROUP = "compute"

ADD_PANEL = (
    "openstack_dashboard.dashboards.project."
    "vm_quarantine.panel.VMQuarantine"
)
