"""Check Linux SUMO installation, Python version, paths and TraCI imports."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path

from sumo_runtime import binary, environment, load_traci, sumo_home


def main() -> None:
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10 or newer is required")
    sumo = binary("sumo")
    netconvert = binary("netconvert")
    traci = load_traci()
    version = subprocess.check_output([sumo, "--version"], text=True, env=environment()).splitlines()[0]
    network_version = subprocess.check_output([netconvert, "--version"], text=True, env=environment()).splitlines()[0]
    print(json.dumps({
        "platform": platform.platform(), "python_version": platform.python_version(),
        "sumo_home": str(sumo_home()), "sumo": sumo, "sumo_version": version,
        "netconvert": netconvert, "netconvert_version": network_version,
        "traci": str(Path(traci.__file__).resolve()),
    }, indent=2))
    if "1.28.0" not in version or "1.28.0" not in network_version:
        raise SystemExit("Expected SUMO 1.28.0")


if __name__ == "__main__":
    main()
