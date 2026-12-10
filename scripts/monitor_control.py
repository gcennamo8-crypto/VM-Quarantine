
#!/usr/bin/env python3

import json
import os
import pwd
import socket
import struct
import subprocess
from pathlib import Path

# Definisce il percorso del Socket Unix, il servizio
# di monitoraggio e l'utente autorizzato a inviare richieste.
SOCKET_PATH = Path(
    "/run/vm-quarantine-control/control.sock"
)

MONITOR_SERVICE = "vm-quarantine-monitor.service"
AUTHORIZED_UID = pwd.getpwnam("stack").pw_uid

# Esegue i comandi systemd per gestire
# il servizio di monitoraggio.
def service_command(action):
    command = [
        "systemctl",
        "--user",
        action,
        MONITOR_SERVICE,
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    return result

# Riceve e gestisce le richieste provenienti da Horizon.
def handle_request(connection):
    # Verifica l'identita' del processo connesso al Socket Unix.
    credentials = connection.getsockopt(
        socket.SOL_SOCKET,
        socket.SO_PEERCRED,
        struct.calcsize("3i"),
    )

    _, uid, _ = struct.unpack("3i", credentials)

    if uid != AUTHORIZED_UID:
        raise PermissionError("Utente non autorizzato")
    # Riceve, decodifica e valida la richiesta JSON,
    # verificando che l'azione richiesta sia consentita.
    connection.settimeout(5)
    data = connection.recv(1024)

    request = json.loads(data.decode("utf-8"))

    if not isinstance(request, dict):
        raise ValueError("Richiesta non valida")

    action = request.get("action")

    if action not in ("start", "stop", "status", "restore"):
        raise ValueError("Azione non consentita")
    # Recupera lo stato e la modalita' di funzionamento
    # del servizio di monitoraggio.
    if action == "status":
        result = service_command("is-active")

        mode_result = subprocess.run(
            [
                "systemctl", "--user", "show",
                MONITOR_SERVICE,
                "-p", "Environment",
                "--value",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )

        environment = mode_result.stdout.strip().split()
        modes = [
            value.partition("=")[2]
            for value in environment
            if value.startswith("VMQ_MODE=")
        ]

        mode = modes[0] if modes else "dry-run"

        if mode not in ("real", "dry-run"):
            raise ValueError("Modalita monitor non valida")

        response = {
            "success": True,
            "status": (
                "active"
                if result.returncode == 0
                else "inactive"
            ),
            "mode": mode,
        }
    # Gestisce il ripristino della VM, verificando lo stato
    # di quarantena, arrestando il monitoraggio e richiamando
    # run_manager.sh. Infine verifica il successo del ripristino.   
    elif action == "restore":
        manager = [
            "sudo", "-n",
            "/opt/vm-quarantine/run_manager.sh",
        ]

        before = subprocess.run(
            manager + ["status"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

        if before.returncode != 0:
            raise RuntimeError("Stato VM non verificabile")

        if "Stato: QUARANTINED" not in before.stdout.splitlines():
            raise ValueError("VM non in quarantena")

        stopped = service_command("stop")

        if stopped.returncode != 0:
            raise RuntimeError("Impossibile arrestare il monitor")

        inactive = service_command("is-active")

        if inactive.returncode == 0:
            raise RuntimeError("Monitor ancora attivo")

        restored = subprocess.run(
            manager + ["restore"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

        after = subprocess.run(
            manager + ["status"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

        success = (
            restored.returncode == 0
            and after.returncode == 0
            and "Stato: NOT_QUARANTINED" in after.stdout.splitlines()
            and "Backup presente: False" in after.stdout.splitlines()
        )

        response = {
            "success": success,
            "action": "restore",
            "message": (
                "VM ripristinata correttamente"
                if success
                else "Ripristino non confermato: verificare Neutron"
            ),
        }

    else:
        result = service_command(action)

        response = {
            "success": result.returncode == 0,
            "action": action,
            "message": (
                "Operazione completata"
                if result.returncode == 0
                else "Operazione non riuscita"
            ),
        }

    connection.sendall(
        json.dumps(response).encode("utf-8")
    )

# Crea e configura il server Unix Socket,
# rimanendo in ascolto delle richieste provenienti da Horizon.
def main():
    if not SOCKET_PATH.parent.is_dir():
        raise RuntimeError(
            "Directory del socket non disponibile"
        )

    if SOCKET_PATH.exists():
        raise RuntimeError(
            "Socket già presente: verificare "
            "che il servizio non sia in esecuzione"
        )

    old_umask = os.umask(0o117)

    try:
        with socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM,
        ) as server:

            server.bind(str(SOCKET_PATH))
            os.chmod(SOCKET_PATH, 0o660)

            server.listen(5)

            print(
                "[VM QUARANTINE] "
                "Servizio di controllo pronto",
                flush=True,
            )

            while True:
                connection, _ = server.accept()

                with connection:
                    try:
                        handle_request(connection)

                    except (
                        OSError,
                        ValueError,
                        RuntimeError,
                        PermissionError,
                        json.JSONDecodeError,
                        subprocess.TimeoutExpired,
                    ):
                        try:
                            connection.sendall(
                                json.dumps({
                                    "success": False,
                                    "message": "Richiesta non elaborata",
                                }).encode("utf-8")
                            )
                        except OSError:
                            pass
    finally:
        os.umask(old_umask)

        if SOCKET_PATH.is_socket():
            SOCKET_PATH.unlink()


if __name__ == "__main__":
    main()
