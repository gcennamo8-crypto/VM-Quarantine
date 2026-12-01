#!/usr/bin/env python3

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

parser = argparse.ArgumentParser()
parser.add_argument("--admin-key", required=True, type=Path)
parser.add_argument("--monitor-key", required=True, type=Path)
args = parser.parse_args()


def read_key(path):
    subprocess.run(
        ["ssh-keygen", "-lf", str(path)],
        check=True,
        stdout=subprocess.DEVNULL
    )

    parts = path.read_text().strip().split()

    if len(parts) < 2 or parts[0] != "ssh-ed25519":
        raise ValueError("Chiave pubblica ED25519 richiesta")

    return " ".join(parts[:2])


admin_key = read_key(args.admin_key)
monitor_key = read_key(args.monitor_key)

if admin_key == monitor_key:
    raise ValueError("Le due chiavi devono essere differenti")

files = []


def add_file(path, content, permissions="0644"):
    files.append({
        "path": path,
        "content": content,
        "owner": "root:root",
        "permissions": permissions
    })


for filename in ("compliance_agent.py", "policy_engine.py"):
    add_file(
        f"/opt/vm-quarantine-agent/src/{filename}",
        (ROOT / "src" / filename).read_text()
    )

add_file(
    "/opt/vm-quarantine-agent/config/ssh-policies.yaml",
    (ROOT / "config/ssh-policies.yaml").read_text()
)

add_file(
    "/opt/vm-quarantine-agent/run_agent.sh",
    (ROOT / "deployment/guest/run_agent.sh").read_text(),
    "0700"
)

add_file(
    "/etc/sudoers.d/vm-quarantine-agent",
    'vm-monitor ALL=(root) NOPASSWD: '
    '/opt/vm-quarantine-agent/run_agent.sh ""\n',
    "0440"
)

add_file(
    "/etc/ssh/sshd_config.d/00-vm-quarantine.conf",
    "PermitRootLogin no\n"
    "PubkeyAuthentication yes\n"
    "PasswordAuthentication no\n"
    "KbdInteractiveAuthentication no\n"
)

add_file(
    "/opt/vm-quarantine-agent/monitor.pub",
    'restrict,command="sudo -n '
    '/opt/vm-quarantine-agent/run_agent.sh" '
    + monitor_key + "\n"
)

config = {
    "users": [
        "default",
        {
            "name": "vm-monitor",
            "shell": "/bin/bash",
            "lock_passwd": True
        }
    ],
    "ssh_authorized_keys": [admin_key],
    "disable_root": True,
    "ssh_pwauth": False,
    "ssh_deletekeys": True,
    "packages": ["python3-yaml", "openssh-server", "sudo"],
    "write_files": files,
    "runcmd": [
        """set -eu
install -d -o vm-monitor -g vm-monitor -m 700 /home/vm-monitor/.ssh
install -o vm-monitor -g vm-monitor -m 600 /opt/vm-quarantine-agent/monitor.pub /home/vm-monitor/.ssh/authorized_keys
visudo -cf /etc/sudoers.d/vm-quarantine-agent
/usr/sbin/sshd -t
systemctl reload ssh
/opt/vm-quarantine-agent/run_agent.sh | python3 -c 'import json,sys; assert json.load(sys.stdin)["status"] == "COMPLIANT"'
echo VMQ_GUEST_READY > /dev/console
"""
    ]
}

print("#cloud-config")
print(json.dumps(config, indent=2))
