
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
# Definisce il percorso del file in cui vengono
# registrati gli eventi del progetto.
LOG_DIR = Path("/var/log/vm-quarantine")
LOG_FILE = LOG_DIR / "events.log"

# Configura il sistema di logging, definendo il livello
# degli eventi da registrare e il formato dei messaggi.
def setup_logger():
    logger = logging.getLogger("vm_quarantine")
    logger.setLevel(logging.INFO)

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )
# Configura la rotazione dei file di log,
# limitando la dimensione a circa 1 MB
# e conservando fino a tre backup.
    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    logger.addHandler(file_handler)

    return logger

# Permette di verificare direttamente il funzionamento
# del sistema di logging attraverso un messaggio di test.
if __name__ == "__main__":
    log = setup_logger()
    log.info("Sistema di logging VM Quarantine avviato")
    print("Messaggio di test registrato.")
