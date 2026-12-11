import importlib.util
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
# Carica il gestore protetto della quarantena
# per verificarne il funzionamento attraverso i test.
spec = importlib.util.spec_from_file_location(
    "protected_manager",
    ROOT / "deployment/host/quarantine_manager.py"
)

manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)

# Raggruppa i test automatici relativi alla quarantena,
# al ripristino e ai controlli di sicurezza.
class TestProtectedManager(unittest.TestCase):
    # Prepara l'ambiente di test simulando le risorse OpenStack
    # e creando una directory temporanea per i backup.
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.vm = "vm-test"
        self.port_id = "port-test"
        self.original = "sg-original"
        self.quarantine = "sg-quarantine"

        self.port = SimpleNamespace(
            device_id=self.vm,
            is_port_security_enabled=True,
            security_group_ids=[self.original]
        )

        self.conn = Mock()
        self.conn.network.get_port.return_value = self.port
        self.conn.network.get_security_group.return_value = Mock()
        self.conn.network.security_group_rules.return_value = []

        def update_port(port_id, security_groups):
            self.port.security_group_ids = security_groups

        self.conn.network.update_port.side_effect = update_port

        for patcher in (
            patch.object(manager, "BACKUP_DIR", Path(self.temp.name)),
            patch.object(manager, "load_target", return_value=(
                self.vm, self.port_id, self.quarantine
            )),
            patch.object(manager.openstack, "connect",
                         return_value=self.conn)
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
    # Esegue l'azione richiesta richiamando
    # la funzione main() del Quarantine Manager.
    def run_action(self, action):
        with patch("sys.argv", ["manager", action]):
            manager.main()
    # Verifica l'applicazione del Security Group di quarantena
    # e la corretta creazione del file di backup.
    def test_quarantine(self):
        self.run_action("quarantine")

        self.assertEqual(
            self.port.security_group_ids,
            [self.quarantine]
        )
        self.assertTrue(
            (Path(self.temp.name) / "vm-test.json").exists()
        )
    # Verifica il ripristino del Security Group originale
    # e l'eliminazione del file di backup.
    def test_restore(self):
        self.run_action("quarantine")
        self.run_action("restore")

        self.assertEqual(
            self.port.security_group_ids,
            [self.original]
        )
        self.assertFalse(
            (Path(self.temp.name) / "vm-test.json").exists()
        )
    # Verifica che venga rifiutata la quarantena di una porta
    # associata a una VM non autorizzata.
    def test_wrong_vm(self):
        self.port.device_id = "unauthorized-vm"

        with self.assertRaises(RuntimeError):
            self.run_action("quarantine")

        self.conn.network.update_port.assert_not_called()
    # Verifica che venga rifiutato un Security Group
    # di quarantena contenente regole di rete.
    def test_unsafe_security_group(self):
        self.conn.network.security_group_rules.return_value = [Mock()]

        with self.assertRaises(RuntimeError):
            self.run_action("quarantine")

        self.conn.network.update_port.assert_not_called()

# Avvia l'esecuzione dei test automatici attraverso unittest.
if __name__ == "__main__":
    unittest.main()
