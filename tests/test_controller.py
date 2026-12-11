import copy
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import compliance_controller as controller
# Definisce il percorso del report JSON
# utilizzato come riferimento per i test.
REPORT_PATH = (
    ROOT / "tests" / "fixtures" / "non_compliant_report.json"
)

# Verifica la correttezza della logica decisionale
# del Compliance Controller.
class TestController(unittest.TestCase):
    # Prepara i dati necessari per ogni test,
    # simulando la configurazione della VM
    # e aggiornando il timestamp del report.
    def setUp(self):
        target = {
            "vm_id": "02952f12-af9a-44f5-87a8-15d3412e599e",
            "vm_name": "vm-security-compliance",
        }

        patcher = patch(
            "compliance_controller.load_target",
            return_value=target
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        self.report = copy.deepcopy(
            json.loads(REPORT_PATH.read_text(encoding="utf-8"))
        )
        self.report["timestamp"] = (
            datetime.now(timezone.utc).isoformat()
        )
    # Verifica che una VM conforme non generi
    # richieste di quarantena o notifiche di violazione.
    def test_compliant_no_quarantine(self):
        for policy in self.report["policies"].values():
            policy["actual"] = policy["expected"]
            policy["status"] = "COMPLIANT"

        self.report["violations"] = []
        self.report["status"] = "COMPLIANT"

        with (
            patch.object(controller, "execute_quarantine") as quarantine,
            patch.object(controller, "notify_compliance_violation") as notify,
            patch.object(controller, "save_horizon_report") as save,
            patch.object(controller, "clear_notification_state") as clear,
        ):
            controller.analyze_report(
                self.report,
                notify=True,
                trusted_source=True,
            )

            quarantine.assert_not_called()
            notify.assert_not_called()
            save.assert_called_once()
            clear.assert_called_once_with(self.report["vm_id"])
    # Verifica che una violazione critica in modalita' DRY-RUN
    # generi una richiesta di quarantena simulata e di notifica.
    def test_non_compliant_dry_run(self):
        with (
            patch.object(controller, "execute_quarantine") as quarantine,
            patch.object(controller, "notify_compliance_violation") as notify,
            patch.object(controller, "save_horizon_report") as save,
        ):
            controller.analyze_report(
                self.report,
                notify=True,
                trusted_source=True,
                apply_quarantine=False,
            )

            quarantine.assert_called_once_with(
                self.report["vm_id"],
                dry_run=True,
            )
            notify.assert_called_once()
            save.assert_called_once()

# Avvia l'esecuzione dei test automatici attraverso unittest.
if __name__ == "__main__":
    unittest.main()
