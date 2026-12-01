#!/usr/bin/env python3

import json
import re
import sys
import ipaddress

target = json.load(sys.stdin)

def validate(value, pattern):
    if not re.fullmatch(pattern, value):
        raise ValueError("Parametro sudoers non valido")
    return value

user = validate(
    target["host_user"],
    r"[a-z_][a-z0-9_-]*"
)

namespace = validate(
    target["network_namespace"],
    r"ovnmeta-[a-f0-9-]{36}"
)

ip = str(ipaddress.IPv4Address(target["vm_ip"]))

key = validate(
    target["ssh_key"],
    r"/[a-zA-Z0-9_./-]+"
)

sock = validate(
    target["ssh_auth_sock"],
    r"/[a-zA-Z0-9_./-]+"
)

if target["vm_user"] != "vm-monitor":
    raise ValueError("Utente SSH non autorizzato")

for action in ("status", "quarantine", "restore"):
    print(
        f"{user} ALL=(root) NOPASSWD: "
        f"/opt/vm-quarantine/run_manager.sh {action}"
    )

command = (
    f"/usr/sbin/ip netns exec {namespace} "
    f"sudo -n -u {user} env "
    f"SSH_AUTH_SOCK={sock} "
    f"ssh -i {key} "
    "-o IdentitiesOnly=yes "
    "-o BatchMode=yes "
    "-o StrictHostKeyChecking=yes "
    "-o ConnectTimeout=10 "
    f"vm-monitor@{ip} "
    "sudo -n /opt/vm-quarantine-agent/run_agent.sh"
)

command = command.replace("=", r"\=")

print(f"{user} ALL=(root) NOPASSWD: {command}")
