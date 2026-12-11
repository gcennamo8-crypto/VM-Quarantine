import copy
import json
import sys
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from compliance_controller import validate_report
# Definisce il percorso del report JSON
# utilizzato come riferimento per i test.
REPORT_PATH = (
    ROOT / "tests" / "fixtures" / "non_compliant_report.json"
)

# Verifica il corretto funzionamento della funzione
# validate_report() del Compliance Controller.
class TestComplianceValidation(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not REPORT_PATH.is_file():
            raise RuntimeError(
                "Report di riferimento non disponibile"
            )

        cls.reference = json.loads(
            REPORT_PATH.read_text(encoding="utf-8")
        )
    # Prepara i dati necessari per ogni test,
    # simulando la configurazione della VM da monitorare.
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

        self.report = copy.deepcopy(self.reference)
        self.report["timestamp"] = (
            datetime.now(timezone.utc).isoformat()
        )
    # Verifica l'accettazione dei report validi
    # e il rifiuto dei report non validi o incoerenti.
    def test_valid_report(self):
        self.assertTrue(validate_report(self.report))
    # Verifica che venga rifiutato un report contenente
    # un UUID della VM non autorizzato.
    def test_invalid_vm_uuid(self):
        self.report["vm_id"] = "uuid-non-autorizzato"

        with self.assertRaisesRegex(
            ValueError, "UUID della VM non autorizzato"
        ):
            validate_report(self.report)

    # Verifica che venga rifiutato un report scaduto.
    def test_expired_timestamp(self):
        from datetime import timedelta

        self.report["timestamp"] = (
            datetime.now(timezone.utc)
            - timedelta(hours=1)
        ).isoformat()

        with self.assertRaisesRegex(
            ValueError, "Report scaduto o con data futura"
        ):
            validate_report(self.report)
    # Verifica che venga rifiutato un report
    # nel quale manca una politica di sicurezza.
    def test_missing_policy(self):
        self.report["policies"].pop("SSH-03")

        with self.assertRaisesRegex(
            ValueError, "Elenco delle policy non corrispondente"
        ):
            validate_report(self.report)
    # Verifica che venga rifiutato un report il cui stato
    # complessivo non e' coerente con le violazioni rilevate.
    def test_inconsistent_status(self):
        self.report["status"] = "COMPLIANT"

        with self.assertRaisesRegex(
            ValueError, "Stato complessivo incoerente"
        ):
            validate_report(self.report)
    # Verifica che venga accettato un report
    # in cui tutte le politiche di sicurezza sono rispettate.
    def test_fully_compliant_report(self):
        for policy in self.report["policies"].values():
            policy["actual"] = policy["expected"]
            policy["status"] = "COMPLIANT"

        self.report["violations"] = []
        self.report["status"] = "COMPLIANT"

        self.assertTrue(validate_report(self.report))

# Avvia l'esecuzione dei test automatici attraverso unittest.
if __name__ == "__main__":
    unittest.main()
