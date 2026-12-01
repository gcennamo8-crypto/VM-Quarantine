#!/usr/bin/env python3

import argparse
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()

    manager = [
        "sudo", "-n",
        "/opt/vm-quarantine/run_manager.sh"
    ]

    if args.restore:
        subprocess.run(
            ["systemctl", "--user", "stop",
             "vm-quarantine-monitor.service"],
            check=True
        )

    subprocess.run(
        manager + ["restore" if args.restore else "status"],
        check=True
    )


if __name__ == "__main__":
    main()
