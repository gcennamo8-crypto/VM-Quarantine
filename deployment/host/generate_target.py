#!/usr/bin/env python3

import argparse
import ipaddress
import json
import pwd
from pathlib import Path

import openstack
# Acquisisce i parametri necessari per identificare la VM,
# l'utente Linux e il Security Group di quarantena.
parser = argparse.ArgumentParser()

parser.add_argument("--vm", required=True)
parser.add_argument("--runtime-user", required=True)
parser.add_argument("--group", default="quarantine-sg")

args = parser.parse_args()
# Stabilisce la connessione con OpenStack
# ed effettua l'autenticazione tramite Keystone.
conn = openstack.connect()
conn.authorize()
# Individua la macchina virtuale attraverso Nova.
server = conn.compute.find_server(
    args.vm, ignore_missing=False
)
# Recupera attraverso Neutron la porta di rete associata
# alla VM e verifica che sia presente una sola porta.
ports = list(
    conn.network.ports(device_id=server.id)
)

if len(ports) != 1:
    raise RuntimeError("Attesa una sola porta Neutron")

port = ports[0]
# Verifica che la sicurezza della porta sia abilitata,
# necessaria per l'applicazione dei Security Group.
if port.is_port_security_enabled is not True:
    raise RuntimeError("Port security non abilitata")
# Recupera l'indirizzo IPv4 della macchina virtuale
# e verifica che sia univoco.
addresses = [
    item["ip_address"]
    for item in port.fixed_ips
    if ipaddress.ip_address(
        item["ip_address"]
    ).version == 4
]

if len(addresses) != 1:
    raise RuntimeError("Atteso un solo indirizzo IPv4")
# Individua il Security Group di quarantena appartenente
# allo stesso progetto OpenStack della macchina virtuale.
groups = list(
    conn.network.security_groups(
        name=args.group,
        project_id=server.project_id,
    )
)

if len(groups) != 1:
    raise RuntimeError("Security Group non univoco")

group = groups[0]
# Verifica che il Security Group di quarantena
# non contenga regole che consentano il traffico.
if list(conn.network.security_group_rules(
    security_group_id=group.id
)):
    raise RuntimeError(
        "Il Security Group di quarantena contiene regole"
    )
# Recupera le informazioni dell'utente Linux
# responsabile dell'esecuzione dei servizi del plugin.
user = pwd.getpwnam(args.runtime_user)
home = Path(user.pw_dir)
# Costruisce la configurazione del target contenente
# le informazioni necessarie per identificare la VM
target = {
    "vm_id": server.id,
    "vm_name": server.name,
    "vm_ip": addresses[0],
    "port_id": port.id,
    "quarantine_sg": group.id,
    "network_namespace": f"ovnmeta-{port.network_id}",
    "vm_user": "vm-monitor",
    "host_user": user.pw_name,
    "ssh_key": str(
        home / ".ssh/vm-quarantine-monitor-key"
    ),
    "ssh_auth_sock": (
        f"/run/user/{user.pw_uid}/vm-quarantine-agent.sock"
    ),
}

print(json.dumps(target, indent=2))
