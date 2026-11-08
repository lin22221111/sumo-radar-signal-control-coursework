"""Check paired baseline runs, signal safety and vehicle completion."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from check_trajectory import check as check_trajectory


ROOT = Path(__file__).resolve().parents[1]


def rows(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle)


def check_one(directory: Path, config: dict) -> dict:
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    metadata = json.loads((directory / "run_metadata.json").read_text(encoding="utf-8"))
    signal = config["signals"]
    parameters = summary["controller_parameters"]
    for key in ("min_green_s", "max_green_s", "yellow_s", "all_red_s"):
        assert parameters[key] == signal[key], (directory, key)
    assert not summary["clearance_limit_reached"]
    assert summary["unfinished_vehicle_count"] == 0
    assert summary["vehicle_count"] == metadata["planned_vehicle_count"]
    assert summary["completed_vehicle_count"] == summary["vehicle_count"]
    assert summary["throughput_vehicles"] == summary["vehicle_count"]
    assert len(summary["stage_metrics"]) == 5
    assert sum(stage["planned_vehicle_count"] for stage in summary["stage_metrics"].values()) == summary["vehicle_count"]

    transitions = list(rows(directory / "phase_transitions.csv"))
    assert len(transitions) == summary["phase_transition_count"]
    previous_time = -1
    for transition in transitions:
        assert int(transition["time_s"]) > previous_time
        previous_time = int(transition["time_s"])
        before, after = int(transition["from_phase"]), int(transition["to_phase"])
        elapsed = int(transition["green_elapsed_s"])
        assert after == (before + 1) % 12
        if before % 3 == 0:
            assert signal["min_green_s"] <= elapsed <= signal["max_green_s"]
            if summary["controller"] == "fixed_time":
                assert elapsed == signal["fixed_green_s"][before // 3]
        elif before % 3 == 1:
            assert elapsed == signal["yellow_s"]
        else:
            assert elapsed == signal["all_red_s"]
    phases = list(rows(directory / "phases.csv"))
    assert phases
    for row in phases:
        phase_index = int(row["phase_index"])
        assert 0 <= phase_index < 12
        state = row["signal_state"]
        if phase_index % 3 == 2:
            assert set(state) == {"r"}
        elif phase_index % 3 == 1:
            assert "G" not in state and "y" in state
        else:
            assert "G" in state and "y" not in state
    for row in rows(directory / "phase_transitions.csv"):
        if int(row["from_phase"]) % 3 == 0:
            assert row["reason"] in {"policy", "max_green"}

    # Summary-only validation runs intentionally omit the large trajectory
    # tables; full seed=0 baseline runs retain and validate them.
    if (directory / "trajectories.csv").exists():
        trajectory = check_trajectory(directory, config)
    else:
        trajectory = {"trajectory_rows": None}
    return {"controller": summary["controller"], "vehicle_count": summary["vehicle_count"],
            "completed": summary["completed_vehicle_count"], "unfinished": summary["unfinished_vehicle_count"],
            "transition_count": len(transitions), "trajectory_rows": trajectory["trajectory_rows"],
            "route_sha256": metadata["demand_route_sha256"], "config_sha256": metadata["config_sha256"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    config = json.loads((ROOT / "config" / "experiment.json").read_text(encoding="utf-8"))
    root = ROOT / "results" / "baseline" / f"seed_{args.seed:04d}"
    fixed = check_one(root / "fixed_time", config)
    actuated = check_one(root / "actuated", config)
    assert fixed["route_sha256"] == actuated["route_sha256"]
    assert fixed["config_sha256"] == actuated["config_sha256"]
    print(json.dumps({"status": "PASS", "seed": args.seed, "runs": [fixed, actuated]}, indent=2))


if __name__ == "__main__":
    main()
