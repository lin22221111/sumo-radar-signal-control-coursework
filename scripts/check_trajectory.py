"""Validate a recorded fixed-time trajectory run against its 293-feature state."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle)


def check(output_dir: Path, config: dict) -> dict:
    schema = json.loads((output_dir / "state_schema.json").read_text(encoding="utf-8"))
    expected_lanes = config["state"]["lane_order"]
    assert len(schema) == 293
    assert [item["index"] for item in schema] == list(range(293))
    assert len([item for item in schema if item["bin_index"] is not None]) == 240
    assert len([item for item in schema if item["lane_name"] is not None and item["bin_index"] is None]) == 48

    states = {int(row["time_s"]): [float(row[f"state_{index:03d}"]) for index in range(293)]
              for row in read_csv(output_dir / "states.csv")}
    intervals = {int(row["time_s"]): row for row in read_csv(output_dir / "intervals.csv")}
    assert states and states.keys() == intervals.keys()
    trajectory_by_lane: dict[tuple[int, str], list[dict]] = defaultdict(list)
    trajectory_by_bin: dict[tuple[int, str, int], list[dict]] = defaultdict(list)
    trajectory_count = 0
    for row in read_csv(output_dir / "trajectories.csv"):
        time_s = int(float(row["time_s"]))
        distance = float(row["distance_to_stop_line_m"])
        index = int(row["bin_index"])
        assert 0 <= distance < config["detector"]["range_upstream_m"]
        assert index == int(distance // config["detector"]["bin_length_m"])
        assert row["lane_name"] in expected_lanes
        trajectory_by_lane[(time_s, row["lane_name"])].append(row)
        trajectory_by_bin[(time_s, row["lane_name"], index)].append(row)
        trajectory_count += 1

    lane_counts: dict[int, int] = defaultdict(int)
    lane_queues: dict[int, int] = defaultdict(int)
    bin_counts: dict[int, int] = defaultdict(int)
    lane_row_count = 0
    for row in read_csv(output_dir / "lane_stats.csv"):
        time_s = int(float(row["time_s"]))
        state_offset = 240 + expected_lanes.index(row["lane_name"]) * 4
        records = trajectory_by_lane[(time_s, row["lane_name"])]
        count = len(records)
        assert count == int(row["vehicle_count"])
        assert sum(int(item["queue_status"]) for item in records) == int(row["queue_count"])
        expected_speed = sum(float(item["speed_m_s"]) for item in records) / count if count else 0.0
        expected_stopped = sum(float(item["stopped_duration_s"]) for item in records)
        assert math.isclose(expected_speed, float(row["mean_speed_m_s"]), abs_tol=1e-9)
        assert math.isclose(expected_stopped, float(row["sum_stopped_duration_s"]), abs_tol=1e-9)
        for offset, feature in enumerate(("vehicle_count", "queue_count", "mean_speed_m_s", "sum_stopped_duration_s")):
            assert math.isclose(states[time_s][state_offset + offset], float(row[feature]), abs_tol=1e-9)
        lane_counts[time_s] += int(row["vehicle_count"])
        lane_queues[time_s] += int(row["queue_count"])
        lane_row_count += 1
    assert lane_row_count == 12 * len(states)
    bin_row_count = 0
    for row in read_csv(output_dir / "bin_stats.csv"):
        time_s = int(float(row["time_s"]))
        state_offset = expected_lanes.index(row["lane_name"]) * 20 + int(row["bin_index"]) * 2
        records = trajectory_by_bin[(time_s, row["lane_name"], int(row["bin_index"]))]
        count = len(records)
        assert count == int(row["vehicle_count"])
        expected_speed = sum(float(item["speed_m_s"]) for item in records) / count if count else 0.0
        assert math.isclose(expected_speed, float(row["mean_speed_m_s"]), abs_tol=1e-9)
        assert math.isclose(states[time_s][state_offset], float(row["vehicle_count"]), abs_tol=1e-9)
        assert math.isclose(states[time_s][state_offset + 1], float(row["mean_speed_m_s"]), abs_tol=1e-9)
        bin_counts[time_s] += int(row["vehicle_count"])
        bin_row_count += 1
    assert bin_row_count == 120 * len(states)
    for time_s, state in states.items():
        count = int(float(intervals[time_s]["vehicle_count"]))
        queue = int(float(intervals[time_s]["queue_count"]))
        assert count == lane_counts[time_s] == bin_counts[time_s]
        assert queue == lane_queues[time_s]
        assert count == sum(state[index] for index in range(0, 240, 2))
        assert count == sum(state[index] for index in range(240, 288, 4))
        assert queue == sum(state[index] for index in range(241, 288, 4))
        assert sum(state[288:292]) in (0.0, 1.0)
        assert state[292] >= 0.0

    assert trajectory_count == sum(lane_counts.values())
    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["trajectory_record_count"] == trajectory_count
    assert summary["vehicle_count"] == len(list(read_csv(output_dir / "trips.csv")))
    assert summary["throughput_vehicles"] == sum(int(row["throughput_vehicles"]) for row in intervals.values())
    return {"status": "PASS", "state_rows": len(states), "trajectory_rows": trajectory_count,
            "vehicle_count": summary["vehicle_count"], "throughput_vehicles": summary["throughput_vehicles"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    config = json.loads((ROOT / "config" / "experiment.json").read_text(encoding="utf-8"))
    directory = args.output_dir or ROOT / "results" / "trajectory" / f"seed_{args.seed:04d}" / "fixed_time"
    print(json.dumps(check(directory, config), indent=2))


if __name__ == "__main__":
    main()
