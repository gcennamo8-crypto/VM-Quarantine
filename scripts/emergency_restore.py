#!/usr/bin/env python3

import argparse
import subprocess

# Permette di verificare lo stato della quarantena
# o ripristinare la VM direttamente da terminale,
# senza utilizzare Horizon.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    # Definisce il comando per richiamare
    # il gestore protetto attraverso run_manager.sh.
    manager = [
        "sudo", "-n",
        "/opt/vm-quarantine/run_manager.sh"
    ]
    # Arresta il monitoraggio prima del ripristino
    # per evitare che la VM venga nuovamente messa in quarantena.
    if args.restore:
        subprocess.run(
            ["systemctl", "--user", "stop",
             "vm-quarantine-monitor.service"],
            check=True
        )
    # Richiama run_manager.sh con l'azione restore
    # se viene specificato --restore, altrimenti
    # con l'azione status per verificare lo stato della VM.
    subprocess.run(
        manager + ["restore" if args.restore else "status"],
        check=True
    )


if __name__ == "__main__":
    main()
