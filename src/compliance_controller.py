
import argparse
import fcntl
import json
import os
import socket
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml

import quarantine as quarantine_manager
from horizon_report import save_horizon_report
from notifier import send_notification
from notification_state import (
    STATE_DIR,
    get_violation_signature,
    load_notification_state,
    save_notification_state,
)


BASE_DIR = Path(__file__).resolve().parent.parent

from target_config import load_target

POLICY_FILE = BASE_DIR / "config" / "ssh-policies.yaml"
NOTIFICATION_LOCK = STATE_DIR / ".notification.lock"

#recupera il report tramite SSH
def fetch_report():
    ssh_auth_sock = os.environ.get("SSH_AUTH_SOCK")

    if ssh_auth_sock != load_target()["ssh_auth_sock"]:
        raise ValueError("Socket SSH Agent non autorizzato")

    if not ssh_auth_sock:
        raise ValueError("SSH Agent non disponibile")

    # Verifica che il percorso sia un socket Unix utilizzabile.
    sock_path = Path(ssh_auth_sock)

    if not sock_path.is_socket():
        raise ValueError("Socket SSH Agent inesistente o non valido")

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(2)
            sock.connect(str(sock_path))
    except (OSError, TimeoutError) as error:
        raise ValueError(
            "Impossibile connettersi all'SSH Agent"
        ) from error

    # Verifica che l'agent contenga almeno una chiave SSH.
    result = subprocess.run(
        ["ssh-add", "-l"],
        env={**os.environ, "SSH_AUTH_SOCK": ssh_auth_sock},
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )

    if result.returncode == 1:
        raise ValueError("SSH Agent senza chiavi caricate")

    if result.returncode != 0:
        raise ValueError("Impossibile verificare le chiavi SSH")

    command = [
        "sudo", "-n",
        "ip", "netns", "exec", load_target()["network_namespace"],
        "sudo", "-n", "-u", load_target()["host_user"],
        "env", f"SSH_AUTH_SOCK={ssh_auth_sock}",
        "ssh",
        "-i", load_target()["ssh_key"],
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "ConnectTimeout=10",
        load_target()["vm_user"] + "@" + load_target()["vm_ip"],
        (
            "sudo -n /opt/vm-quarantine-agent/run_agent.sh"
        ),
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    return json.loads(result.stdout)

#verifica le validità e la coerenza del report
def validate_report(report):
    if not isinstance(report, dict):
        raise ValueError("Report JSON non valido")

    if report.get("vm_id") != load_target()["vm_id"]:
        raise ValueError("UUID della VM non autorizzato")

    if report.get("vm_name") != load_target()["vm_name"]:
        raise ValueError("Nome VM non corrispondente")

    timestamp = report.get("timestamp")

    if not isinstance(timestamp, str):
        raise ValueError("Timestamp mancante o non valido")

    try:
        report_time = datetime.fromisoformat(timestamp)
    except ValueError as error:
        raise ValueError(
            "Formato timestamp non valido"
        ) from error

    if report_time.tzinfo is None:
        raise ValueError("Timestamp senza fuso orario")

    age = (
        datetime.now(timezone.utc)
        - report_time.astimezone(timezone.utc)
    ).total_seconds()

    if abs(age) > 300:
        raise ValueError("Report scaduto o con data futura")

    with POLICY_FILE.open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    if (
        not isinstance(config, dict)
        or not isinstance(config.get("policies"), dict)
    ):
        raise ValueError("Configurazione policy locale non valida")

    trusted_policies = config["policies"]
    reported_policies = report.get("policies")

    if not isinstance(reported_policies, dict):
        raise ValueError("Sezione policies non valida")

    if set(reported_policies) != set(trusted_policies):
        raise ValueError(
            "Elenco delle policy non corrispondente"
        )

    expected_violations = []
    has_unknown = False

    for policy_id, trusted in trusted_policies.items():
        if not isinstance(trusted, dict):
            raise ValueError(
                f"Configurazione locale non valida: {policy_id}"
            )

        reported = reported_policies[policy_id]

        if not isinstance(reported, dict):
            raise ValueError(f"Policy {policy_id} non valida")

        parameter = trusted["parameter"]
        expected = str(trusted["expected"]).lower()
        severity = trusted["severity"]

        if reported.get("parameter") != parameter:
            raise ValueError(f"Parametro errato: {policy_id}")

        if reported.get("expected") != expected:
            raise ValueError(
                f"Valore atteso errato: {policy_id}"
            )

        if reported.get("severity") != severity:
            raise ValueError(f"Gravità errata: {policy_id}")

        actual = reported.get("actual")

        if actual is not None and not isinstance(actual, str):
            raise ValueError(
                f"Valore effettivo non valido: {policy_id}"
            )

        if actual is None:
            expected_status = "UNKNOWN"
            has_unknown = True

        elif actual.lower() == expected:
            expected_status = "COMPLIANT"

        else:
            expected_status = "NON_COMPLIANT"

            expected_violations.append({
                "policy_id": policy_id,
                "parameter": parameter,
                "actual": actual,
                "expected": expected,
                "severity": severity,
            })

        if reported.get("status") != expected_status:
            raise ValueError(f"Stato incoerente: {policy_id}")

    violations = report.get("violations")

    if not isinstance(violations, list):
        raise ValueError("Elenco violazioni non valido")

    if violations != expected_violations:
        raise ValueError(
            "Violazioni incoerenti con le policy"
        )

    if has_unknown:
        expected_overall = "UNKNOWN"
    elif expected_violations:
        expected_overall = "NON_COMPLIANT"
    else:
        expected_overall = "COMPLIANT"

    if report.get("status") != expected_overall:
        raise ValueError("Stato complessivo incoerente")

    return True


def check_quarantine_state():
    """
    Controlla tramite Neutron se la VM e' gia' isolata.
    """
    conn = quarantine_manager.connect()

    vm, group, ports = quarantine_manager.get_resources(
        conn, load_target()["vm_id"]
    )

    if vm.id != load_target()["vm_id"]:
        raise RuntimeError("Identita' OpenStack inattesa")

    if not ports:
        raise RuntimeError(
            "Nessuna porta Neutron trovata: "
            "stato quarantena non verificabile"
        )

    isolated_ports = []

    for port in ports:
        groups = set(port.security_group_ids or [])

        if group.id in groups and groups != {group.id}:
            raise RuntimeError(
                f"Security Group misti sulla porta {port.id}"
            )

        isolated_ports.append(groups == {group.id})

    if all(isolated_ports):
        return "QUARANTINED"

    if any(isolated_ports):
        raise RuntimeError(
            "Quarantena parziale: verifica manuale necessaria"
        )

    return "NOT_QUARANTINED"



def check_protected_quarantine_state():
    """Consulta lo stato del gestore root senza modificare Neutron."""
    result = subprocess.run(
        [
            "sudo",
            "-n",
            "/opt/vm-quarantine/run_manager.sh",
            "status",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )

    statuses = [
        line.partition(":")[2].strip()
        for line in result.stdout.splitlines()
        if line.startswith("Stato:")
    ]

    if len(statuses) != 1:
        raise RuntimeError(
            "Risposta del gestore privilegiato non valida"
        )

    status = statuses[0]

    if status not in {
        "NOT_QUARANTINED",
        "QUARANTINED",
        "PARTIAL",
        "INCONSISTENT",
    }:
        raise RuntimeError(
            "Stato del gestore privilegiato sconosciuto"
        )

    return status


def execute_quarantine(vm_id, dry_run=True):
    if vm_id != load_target()["vm_id"]:
        raise ValueError(
            "Tentativo di quarantena su VM non autorizzata"
        )

    if dry_run:
        print("\\n[OPENSTACK NEUTRON - DRY RUN]", flush=True)

        command = [
            str(BASE_DIR / ".venv" / "bin" / "python"),
            str(BASE_DIR / "src" / "quarantine.py"),
            "quarantine",
            "--vm",
            vm_id,
            "--dry-run",
        ]
    else:
        print("\\n[OPENSTACK NEUTRON - REALE]", flush=True)

        command = [
            "sudo",
            "-n",
            "/opt/vm-quarantine/run_manager.sh",
            "quarantine",
        ]

    subprocess.run(
        command,
        check=True,
        timeout=60,
    )


@contextmanager
def notification_lock():
    STATE_DIR.mkdir(mode=0o700, exist_ok=True)

    fd = os.open(
        NOTIFICATION_LOCK,
        os.O_CREAT | os.O_RDWR,
        0o600,
    )

    with os.fdopen(fd, "r+") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)

        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def notify_compliance_violation(report, critical_violations):
    vm_id = report["vm_id"]
    vm_name = report["vm_name"]

    signature = get_violation_signature(
        critical_violations
    )

    with notification_lock():
        state = load_notification_state()

        previous = state.get(vm_id, {})
        previous_signature = previous.get(
            "notified_violations", []
        )

        if previous_signature == signature:
            print(
                "\n[EMAIL] Violazione gia' notificata. "
                "Nessuna nuova email inviata."
            )
            return True

        message = (
            "Rilevata configurazione SSH non conforme.\n"
            f"VM UUID: {vm_id}\n"
            f"Policy violate: {', '.join(signature)}\n"
            "Gravita': critical\n"
            "Stato: DRY RUN\n"
            "Quarantena NON applicata."
        )

        sent = send_notification(
            event="SSH_COMPLIANCE_VIOLATION_DRY_RUN",
            vm_name=vm_name,
            message=message,
        )

        if sent is not True:
            print(
                "[STATO] Email non confermata: "
                "violazione non registrata."
            )
            return False

        state[vm_id] = {
            "notified_violations": signature,
            "last_notification": (
                datetime.now(timezone.utc).isoformat()
            ),
        }

        save_notification_state(state)

        print(
            "[STATO] Violazione registrata come notificata."
        )
        return True


def clear_notification_state(vm_id):
    with notification_lock():
        state = load_notification_state()

        if vm_id not in state:
            print(
                "[STATO] Nessuna notifica precedente da azzerare."
            )
            return

        del state[vm_id]
        save_notification_state(state)

        print(
            "[STATO] VM conforme: stato notifiche azzerato."
        )

# Analizza il report di conformità e individua eventuali violazioni
# critiche che richiedono l'applicazione della quarantena.
def analyze_report(
    report,
    notify=False,
    trusted_source=False,
    apply_quarantine=False,
):
    validate_report(report)

    # Pubblica soltanto report verificati e ottenuti dalla VM.
    if trusted_source:
        save_horizon_report(report)

    critical_violations = [
        violation
        for violation in report["violations"]
        if violation.get("severity") == "critical"
    ]

    print("\n[VM QUARANTINE - COMPLIANCE CONTROLLER]")
    print(f"VM: {report['vm_name']}")
    print(f"UUID: {report['vm_id']}")
    print(f"Stato: {report['status']}")

    if report["status"] == "UNKNOWN":
        print(
            "\n[ATTENZIONE] Verifica SSH incompleta. "
            "Nessuna quarantena applicata."
        )
        print("[STATO] Notifiche precedenti conservate.")
        return

    if critical_violations:
        print("\nViolazioni critiche rilevate:")

        for violation in critical_violations:
            print(f"- {violation['policy_id']}")
#controllo della provenienza del report che non sia fornito manualemente
        if not trusted_source:
            print(
                "[SICUREZZA] Report stdin: "
                "operazioni Neutron disabilitate."
            )
            return

        if apply_quarantine:
            print(
                "\n[AZIONE] Richiesta quarantena reale."
            )

            execute_quarantine(
                report["vm_id"],
                dry_run=False,
            )

            print(
                "[AZIONE] Operazione di quarantena "
                "terminata."
            )

            # Il gestore protetto non invia email.
            # Notifichiamo solo dopo il successo di Neutron.
            message = (
                "Quarantena reale applicata tramite Neutron.\\n"
                f"VM UUID: {report['vm_id']}\\n"
                "Policy critiche violate: "
                + ", ".join(
                    violation["policy_id"]
                    for violation in critical_violations
                )
                + "\\nSecurity Group di quarantena applicato."
            )

            sent = send_notification(
                event="QUARANTINE_APPLIED",
                vm_name=report["vm_name"],
                message=message,
            )

            if not sent:
                print(
                    "[ATTENZIONE] Quarantena applicata, "
                    "ma notifica email non riuscita."
                )

            return

        print(
            "Quarantena richiesta, ma NON applicata."
        )

        execute_quarantine(
            report["vm_id"],
            dry_run=True,
        )

        if notify:
            notify_compliance_violation(
                report,
                critical_violations,
            )

    else:
        print("\nNessuna violazione critica rilevata.")

        if (
            notify
            and trusted_source
            and report["status"] == "COMPLIANT"
        ):
            clear_notification_state(report["vm_id"])


def main():
    parser = argparse.ArgumentParser(
        description="VM Quarantine - Compliance Controller"
    )

    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Recupera il report Debian tramite SSH",
    )

    parser.add_argument(
        "--notify",
        action="store_true",
        help="Invia email senza duplicati in DRY RUN",
    )

    parser.add_argument(
        "--apply-quarantine",
        action="store_true",
        help=(
            "ABILITA la quarantena reale tramite Neutron. "
            "Usare soltanto per test controllati."
        ),
    )

    args = parser.parse_args()

    try:
        if args.notify and not args.fetch:
            raise ValueError(
                "L'opzione --notify richiede --fetch"
            )

        if args.apply_quarantine and not args.fetch:
            raise ValueError(
                "La quarantena reale richiede --fetch"
            )

        if args.fetch:
            protected_status = check_protected_quarantine_state()

            if protected_status in {"PARTIAL", "INCONSISTENT"}:
                raise RuntimeError(
                    "Stato operativo anomalo: "
                    + protected_status
                )

            status = check_quarantine_state()

            if status != protected_status:
                raise RuntimeError(
                    "Stati Neutron e gestore non coerenti: "
                    f"{status} / {protected_status}"
                )

            if status == "QUARANTINED":
                print(
                    "\n[VM QUARANTINE] "
                    "La VM e' gia' isolata tramite Neutron."
                )
                print(
                    "Nessun nuovo tentativo SSH o "
                    "di quarantena."
                )
                return

            report = fetch_report()

        else:
            report = json.load(sys.stdin)

        analyze_report(
            report,
            notify=args.notify,
            trusted_source=args.fetch,
            apply_quarantine=args.apply_quarantine,
        )

    except subprocess.TimeoutExpired:
        print(
            "ERRORE: Timeout SSH o Neutron",
            file=sys.stderr,
        )
        raise SystemExit(1)

    except subprocess.CalledProcessError as error:
        print(
            f"ERRORE: Comando esterno fallito "
            f"(codice {error.returncode})",
            file=sys.stderr,
        )

        if error.stderr:
            print(error.stderr.strip(), file=sys.stderr)

        raise SystemExit(1)

    except (
        json.JSONDecodeError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        OSError,
        yaml.YAMLError,
    ) as error:
        print(
            f"ERRORE: {error}",
            file=sys.stderr,
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
