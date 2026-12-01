#!/usr/bin/env python3

import argparse
import json
import os
from pathlib import Path
import openstack

TARGET_FILE = Path("/etc/vm-quarantine-target.json")
BACKUP_DIR = Path("/var/lib/vm-quarantine")


def load_target():
    from uuid import UUID
    import stat

    with TARGET_FILE.open("r", encoding="utf-8") as file:
        info = os.fstat(file.fileno())

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0
            or info.st_mode & 0o022
        ):
            raise RuntimeError("Configurazione non protetta")

        config = json.load(file)

    return tuple(
        str(UUID(config[key]))
        for key in ("vm_id", "port_id", "quarantine_sg")
    )



def get_port(conn, VM_ID, PORT_ID):
    port = conn.network.get_port(PORT_ID)

    if port is None or port.device_id != VM_ID:
        raise RuntimeError("Identita VM non valida")

    if not port.is_port_security_enabled:
        raise RuntimeError("Port security disabilitata")

    return port


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["status", "quarantine", "restore"]
    )
    args = parser.parse_args()

    VM_ID, PORT_ID, QUARANTINE_SG = load_target()

    BACKUP = BACKUP_DIR / f"{VM_ID}.json"

    conn = openstack.connect()
    conn.authorize()

    port = get_port(conn, VM_ID, PORT_ID)
    current = set(port.security_group_ids or [])

    if args.action == "status":
        print("VM:", VM_ID)
        print("Security Group:", sorted(current))
        print("Backup presente:", BACKUP.exists())
        if current == {QUARANTINE_SG}:
            status = "QUARANTINED"
        elif QUARANTINE_SG in current:
            status = "PARTIAL"
        elif BACKUP.exists():
            status = "INCONSISTENT"
        else:
            status = "NOT_QUARANTINED"

        print("Stato:", status)
        return

    if args.action == "quarantine":
        if BACKUP.exists():
            raise RuntimeError("Backup gia presente")

        if not current or QUARANTINE_SG in current:
            raise RuntimeError("Stato iniziale non valido")

        group = conn.network.get_security_group(QUARANTINE_SG)
        if group is None:
            raise RuntimeError("Security Group non trovato")

        rules = list(conn.network.security_group_rules(
            security_group_id=QUARANTINE_SG
        ))
        if rules:
            raise RuntimeError("Il gruppo contiene regole")

        backup = {
            "vm_id": VM_ID,
            "port_id": PORT_ID,
            "security_groups": sorted(current)
        }

        fd = os.open(
            BACKUP,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600
        )
        with os.fdopen(fd, "w") as file:
            json.dump(backup, file)
            file.flush()
            os.fsync(file.fileno())

        conn.network.update_port(
            PORT_ID,
            security_groups=[QUARANTINE_SG]
        )

        updated = get_port(conn, VM_ID, PORT_ID)
        if set(updated.security_group_ids or []) != {QUARANTINE_SG}:
            raise RuntimeError("Isolamento non verificato")

        print("[OK] QUARANTINED")
        return

    if not BACKUP.is_file():
        raise RuntimeError("Backup mancante")

    with BACKUP.open() as file:
        backup = json.load(file)

    if backup["vm_id"] != VM_ID or backup["port_id"] != PORT_ID:
        raise RuntimeError("Backup non corrispondente")

    original = backup["security_groups"]

    if not original or QUARANTINE_SG in original:
        raise RuntimeError("Backup non valido")

    if current != {QUARANTINE_SG}:
        raise RuntimeError("Stato inatteso: ripristino rifiutato")

    conn.network.update_port(
        PORT_ID,
        security_groups=original
    )

    updated = get_port(conn, VM_ID, PORT_ID)
    if set(updated.security_group_ids or []) != set(original):
        raise RuntimeError("Ripristino non verificato")

    BACKUP.unlink()
    print("[OK] RESTORED")


if __name__ == "__main__":
    main()
