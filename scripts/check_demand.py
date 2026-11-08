"""Acceptance checks for the reproducible demand generator."""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from generate_demand import CONFIG_PATH, generate


ROOT = Path(__file__).resolve().parents[1]


def check_seed(config: dict, seed: int, root: Path) -> tuple[dict, dict]:
    first_dir = root / f"seed_{seed}_a"
    second_dir = root / f"seed_{seed}_b"
    other_dir = root / f"seed_{seed + 1}"
    first = generate(config, seed, first_dir)
    second = generate(config, seed, second_dir)
    other = generate(config, seed + 1, other_dir)
    assert first["route_sha256"] == second["route_sha256"], "same seed is not reproducible"
    assert first["route_sha256"] != other["route_sha256"], "different seeds produced identical routes"
    assert first["vehicle_count"] > 0

    configured_approach = config["demand"]["approach_share"]
    total = first["vehicle_count"]
    for approach, configured in configured_approach.items():
        observed = first["actual_approach_counts"][approach] / total
        # Poisson noise and minute fluctuations are expected. This catches a
        # swapped direction or a badly scaled approach split.
        assert abs(observed - configured) < 0.10, (approach, observed, configured)
    for stage in first["stage_summary"].values():
        assert stage["actual_count"] > 0
        assert sum(stage["turn_counts"].values()) == stage["actual_count"]
        assert abs(sum(stage["turn_shares"].values()) - 1.0) < 1e-9
    assert abs(sum(first["actual_turn_shares"].values()) - 1.0) < 1e-9
    return first, other


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="demand-check-") as temp:
        first, other = check_seed(config, args.seed, Path(temp))
    print(json.dumps({
        "status": "PASS",
        "seed": args.seed,
        "same_seed_route_sha256": first["route_sha256"],
        "different_seed_route_sha256": other["route_sha256"],
        "vehicle_count": first["vehicle_count"],
        "actual_turn_shares": first["actual_turn_shares"],
    }, indent=2))


if __name__ == "__main__":
    main()
