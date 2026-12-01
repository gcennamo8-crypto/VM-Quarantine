#!/bin/bash
set -euo pipefail

export PATH=/usr/sbin:/usr/bin:/sbin:/bin

exec /usr/bin/python3 -I -B -c '
import sys
import runpy
sys.path.insert(0, "/opt/vm-quarantine-agent/src")
sys.argv = ["compliance_agent.py", "--json"]
runpy.run_path(
    "/opt/vm-quarantine-agent/src/compliance_agent.py",
    run_name="__main__"
)
'
