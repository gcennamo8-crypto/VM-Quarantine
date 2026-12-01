import json
import os
import stat
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from uuid import UUID
from ipaddress import IPv4Address

TARGET_FILE = Path("/etc/vm-quarantine-target.json")


@lru_cache(maxsize=1)
def load_target():
    fd = os.open(
        TARGET_FILE,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    )

    with os.fdopen(fd, "r", encoding="utf-8") as file:
        info = os.fstat(file.fileno())

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0
            or info.st_mode & 0o022
        ):
            raise RuntimeError("Configurazione non protetta")

        config = json.load(file)

    for key in ("vm_id", "port_id", "quarantine_sg"):
        config[key] = str(UUID(config[key]))

    config["vm_ip"] = str(IPv4Address(config["vm_ip"]))

    for key in (
        "vm_name", "vm_user", "host_user",
        "network_namespace", "ssh_key", "ssh_auth_sock"
    ):
        if not isinstance(config[key], str) or not config[key]:
            raise ValueError(f"Parametro non valido: {key}")

    for key in ("ssh_key", "ssh_auth_sock"):
        if not Path(config[key]).is_absolute():
            raise ValueError(f"Percorso non valido: {key}")

    return MappingProxyType(config)
