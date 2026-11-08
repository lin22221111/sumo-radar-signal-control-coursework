#!/usr/bin/env bash
set -euo pipefail

# Run from the project root in an activated Python 3.10+ environment.
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"
wheel_dir="$project_root/.tools/sumo/linux"
sumo_wheel="$wheel_dir/eclipse_sumo-1.28.0-py3-none-manylinux_2_28_x86_64.whl"
data_wheel="$wheel_dir/sumo_data-1.28.0-py3-none-any.whl"

python - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit("Python 3.10 or newer is required")
PY

if [[ -f "$sumo_wheel" && -f "$data_wheel" ]]; then
    (
        cd "$wheel_dir"
        printf '%s  %s\n' \
            'ec7042794e5ab1d806b90a5983aeda4a978dc4224141b94c0ff3affeeb4ec977' \
            "$(basename "$sumo_wheel")" \
            '1f934259d328ed42d12ae0852bae654c79457debbf68b51406aa817c2088b037' \
            "$(basename "$data_wheel")" | sha256sum -c
    )
    python -m pip install "$data_wheel" "$sumo_wheel"
else
    python -m pip install "eclipse-sumo==1.28.0" "sumo-data==1.28.0"
fi

python - <<'PY'
import sumo
from pathlib import Path

home = Path(sumo.__file__).resolve().parent
print(f"SUMO_HOME={home}")
print(f"sumo={home / 'bin' / 'sumo'}")
print(f"netconvert={home / 'bin' / 'netconvert'}")
PY

python - <<'PY'
import shutil
import sumo
from pathlib import Path

home = Path(sumo.__file__).resolve().parent
for name in ("sumo", "netconvert"):
    path = home / "bin" / name
    if not path.is_file() and shutil.which(name) is None:
        raise SystemExit(f"Missing SUMO executable: {name}")
print("SUMO installation: PASS")
PY
