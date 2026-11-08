"""Run the fixed-time controller while recording TraCI trajectory states."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
from trajectory_sensor import TrajectorySensor, write_rows
from sumo_runtime import binary, load_traci, environment


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "experiment.json"


def phase_info(traci, phase_index: int, now_s: float, green_started_s: float,
               last_green_phase: int | None) -> tuple[int, float, str, float, int | None]:
    phase_group = phase_index // 3
    state = traci.trafficlight.getRedYellowGreenState("J")
    if phase_index % 3 == 0:
        if phase_index != last_green_phase:
            green_started_s = now_s
            last_green_phase = phase_index
        green_elapsed = now_s - green_started_s
    else:
        green_elapsed = 0.0
        last_green_phase = None
    return phase_group, green_elapsed, state, green_started_s, last_green_phase


def parse_tripinfo(path: Path) -> list[dict]:
    if not path.exists():
        return []
    root = ET.parse(path).getroot()
    rows = []
    for item in root.findall("tripinfo"):
        rows.append({
            "vehicle_id": item.get("id", ""),
            "depart_s": float(item.get("depart", "nan")),
            "arrival_s": float(item.get("arrival", "nan")),
            "duration_s": float(item.get("duration", "nan")),
            "waiting_time_s": float(item.get("waitingTime", "nan")),
            "time_loss_s": float(item.get("timeLoss", "nan")),
            "route_length_m": float(item.get("routeLength", "nan")),
            "depart_delay_s": float(item.get("departDelay", "nan")),
            "depart_lane": item.get("departLane", ""),
        })
    return rows


def planned_departures(path: Path, stages: list[dict]) -> dict[str, dict]:
    planned = {}
    for item in ET.parse(path).getroot().findall("vehicle"):
        time_s = float(item.get("depart"))
        stage_name = next(stage["name"] for stage in stages
                          if stage["start_s"] <= time_s < stage["end_s"])
        planned[item.get("id")] = {"planned_depart_s": time_s, "planned_stage": stage_name}
    return planned


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--demand-dir", type=Path,
                        help="generated demand directory (default: results/demand/seed_N)")
    parser.add_argument("--output-dir", type=Path,
                        help="record directory (default: results/trajectory/seed_N/fixed_time)")
    parser.add_argument("--sumo", type=Path, help="path to the SUMO executable")
    args = parser.parse_args()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    demand_dir = args.demand_dir or ROOT / "results" / "demand" / f"seed_{args.seed:04d}"
    output_dir = args.output_dir or ROOT / "results" / "trajectory" / f"seed_{args.seed:04d}" / "fixed_time"
    output_dir.mkdir(parents=True, exist_ok=True)
    if not (demand_dir / "demand.rou.xml").is_file():
        raise SystemExit(f"Demand file not found: {demand_dir / 'demand.rou.xml'}; run generate_demand.py first")

    sumo = binary("sumo", args.sumo)
    traci = load_traci()
    os.environ.update(environment())

    tripinfo_path = output_dir / "tripinfo.xml"
    command = [sumo, "-c", str(demand_dir / "demand.sumocfg"), "--no-step-log", "true",
               "--collision.action", "warn", "--collision.check-junctions", "true",
               "--tripinfo-output", str(tripinfo_path), "--tripinfo-output.write-unfinished", "true"]
    traci.start(command)
    sumo_version = traci.getVersion()[1]
    sensor = TrajectorySensor(traci, config)
    trajectory_rows: list[dict] = []
    lane_rows: list[dict] = []
    bin_rows: list[dict] = []
    state_rows: list[dict] = []
    phase_rows: list[dict] = []
    interval_rows: list[dict] = []
    queue_by_time: dict[int, int] = {}
    stage_names = {stage["name"]: stage for stage in config["demand"]["stages"]}
    green_started_s = 0.0
    last_green_phase: int | None = 0
    crossed_junction: set[str] = set()
    max_time_s = int(config["simulation"]["demand_end_s"] + config["simulation"]["clearance_max_s"])
    try:
        while traci.simulation.getMinExpectedNumber() > 0 and traci.simulation.getTime() < max_time_s:
            traci.simulationStep()
            now_s = float(traci.simulation.getTime())
            phase_index = int(traci.trafficlight.getPhase("J"))
            phase_group, green_elapsed, signal_state, green_started_s, last_green_phase = phase_info(
                traci, phase_index, now_s, green_started_s, last_green_phase)
            # A yellow/all-red interval has no active green phase. Its one-hot
            # entries are all zero, while phases.csv retains the transition ID.
            observed = sensor.observe(now_s, phase_group if phase_index % 3 == 0 else -1,
                                      green_elapsed)
            trajectory_rows.extend(observed["records"])
            lane_rows.extend(observed["lane_rows"])
            bin_rows.extend(observed["bin_rows"])
            state_rows.append({"time_s": int(now_s), **{f"state_{i:03d}": value for i, value in enumerate(observed["state"])}})
            phase_rows.append({"time_s": int(now_s), "phase_index": phase_index,
                               "phase_group": phase_group, "green_elapsed_s": green_elapsed,
                               "signal_state": signal_state})
            queue_by_time[int(now_s)] = observed["queue_count"]
            arrived_vehicles = len(traci.simulation.getArrivedIDList())
            crossed_this_step = 0
            for vehicle_id in traci.vehicle.getIDList():
                if vehicle_id not in crossed_junction and traci.vehicle.getRoadID(vehicle_id).endswith("_out"):
                    crossed_junction.add(vehicle_id)
                    crossed_this_step += 1
            phase_rows[-1]["throughput_vehicles"] = crossed_this_step
            phase_rows[-1]["arrived_vehicles"] = arrived_vehicles
            interval_rows.append({
                "time_s": int(now_s), "vehicle_count": observed["vehicle_count"],
                "queue_count": observed["queue_count"],
                "mean_speed_m_s": observed["mean_speed_m_s"],
                "sum_waiting_time_s_truth": observed["sum_waiting_time_s"],
                "new_stop_events": observed["new_stop_events"],
                "stopped_vehicle_seconds": observed["queue_count"] * float(config["simulation"]["step_s"]),
                "throughput_vehicles": crossed_this_step,
                "arrived_vehicles": arrived_vehicles,
            })
    finally:
        traci.close()

    trip_rows = parse_tripinfo(tripinfo_path)
    planned = planned_departures(demand_dir / "demand.rou.xml", config["demand"]["stages"])
    for row in trip_rows:
        row.update(planned.get(row["vehicle_id"], {"planned_depart_s": -1.0,
                                                   "planned_stage": "unknown"}))
        row["stop_events_in_detector"] = sensor.stop_events_by_vehicle.get(row["vehicle_id"], 0)
    assert len(trip_rows) == len(planned), (len(trip_rows), len(planned))
    assert {row["vehicle_id"] for row in trip_rows} == set(planned)
    stage_metrics = {}
    for name, stage in stage_names.items():
        interval_queues = [value for time, value in queue_by_time.items()
                           if stage["start_s"] < time <= stage["end_s"]]
        trips = [row for row in trip_rows if row["planned_stage"] == name]
        throughput = sum(row["throughput_vehicles"] for row in phase_rows
                         if stage["start_s"] < row["time_s"] <= stage["end_s"])
        interval_stage = [row for row in interval_rows
                          if stage["start_s"] < row["time_s"] <= stage["end_s"]]
        completed = [row for row in trips if row["arrival_s"] >= 0]
        stage_metrics[name] = {
            "start_s": stage["start_s"], "end_s": stage["end_s"],
            "mean_queue_vehicles": sum(interval_queues) / len(interval_queues) if interval_queues else 0.0,
            "max_queue_vehicles": max(interval_queues) if interval_queues else 0,
            "planned_vehicle_count": len(trips),
            "completed_vehicle_count": len(completed),
            "unfinished_vehicle_count": len(trips) - len(completed),
            "throughput_vehicles_by_crossing_time": throughput,
            "mean_detector_speed_m_s": sum(row["mean_speed_m_s"] for row in interval_stage) / len(interval_stage) if interval_stage else 0.0,
            "new_stop_events_in_stage": sum(row["new_stop_events"] for row in interval_stage),
            "stopped_vehicle_seconds_in_stage": sum(row["stopped_vehicle_seconds"] for row in interval_stage),
            "mean_time_loss_s": sum(row["time_loss_s"] for row in completed) / len(completed) if completed else 0.0,
            "mean_waiting_time_s": sum(row["waiting_time_s"] for row in completed) / len(completed) if completed else 0.0,
            "mean_travel_time_s": sum(row["duration_s"] for row in completed) / len(completed) if completed else 0.0,
            "mean_depart_delay_s": sum(row["depart_delay_s"] for row in completed) / len(completed) if completed else 0.0,
            "mean_stop_events_in_detector_per_vehicle": sum(row["stop_events_in_detector"] for row in completed) / len(completed) if completed else 0.0,
        }

    write_rows(output_dir / "trajectories.csv", trajectory_rows,
               ["time_s", "vehicle_id", "lane_id", "lane_name", "distance_to_stop_line_m",
                "speed_m_s", "acceleration_m_s2", "sumo_acceleration_m_s2", "waiting_time_s", "stopped_duration_s",
                "queue_status", "new_stop_event", "bin_index"])
    write_rows(output_dir / "lane_stats.csv", lane_rows,
               ["time_s", "lane_name", "vehicle_count", "queue_count", "mean_speed_m_s", "sum_stopped_duration_s"])
    write_rows(output_dir / "bin_stats.csv", bin_rows,
               ["time_s", "lane_name", "bin_index", "bin_start_m", "bin_end_m", "vehicle_count", "mean_speed_m_s"])
    write_rows(output_dir / "states.csv", state_rows, ["time_s"] + [f"state_{i:03d}" for i in range(293)])
    (output_dir / "state_schema.json").write_text(json.dumps(sensor.state_schema(), indent=2), encoding="utf-8")
    write_rows(output_dir / "phases.csv", phase_rows,
               ["time_s", "phase_index", "phase_group", "green_elapsed_s", "signal_state",
                "throughput_vehicles", "arrived_vehicles"])
    write_rows(output_dir / "intervals.csv", interval_rows,
               ["time_s", "vehicle_count", "queue_count", "mean_speed_m_s", "sum_waiting_time_s_truth",
                "new_stop_events", "stopped_vehicle_seconds", "throughput_vehicles", "arrived_vehicles"])
    minute_rows = []
    for start in range(0, int(config["simulation"]["demand_end_s"]), 60):
        rows = [row for row in interval_rows if start < row["time_s"] <= start + 60]
        stage_name = next(stage["name"] for stage in config["demand"]["stages"]
                          if stage["start_s"] <= start < stage["end_s"])
        minute_rows.append({
            "minute_start_s": start, "stage": stage_name,
            "mean_queue_vehicles": sum(row["queue_count"] for row in rows) / len(rows) if rows else 0.0,
            "max_queue_vehicles": max((row["queue_count"] for row in rows), default=0),
            "mean_detector_speed_m_s": sum(row["mean_speed_m_s"] for row in rows) / len(rows) if rows else 0.0,
            "throughput_vehicles": sum(row["throughput_vehicles"] for row in rows),
            "arrived_vehicles": sum(row["arrived_vehicles"] for row in rows),
            "new_stop_events": sum(row["new_stop_events"] for row in rows),
        })
    write_rows(output_dir / "minute_metrics.csv", minute_rows,
               ["minute_start_s", "stage", "mean_queue_vehicles", "max_queue_vehicles",
                "mean_detector_speed_m_s", "throughput_vehicles", "arrived_vehicles", "new_stop_events"])
    write_rows(output_dir / "trips.csv", trip_rows,
               ["vehicle_id", "depart_s", "arrival_s", "duration_s", "waiting_time_s", "time_loss_s",
                "route_length_m", "depart_delay_s", "depart_lane", "planned_depart_s", "planned_stage",
                "stop_events_in_detector"])
    summary = {
        "controller": "fixed_time", "demand_seed": args.seed,
        "state_dimension": 293, "detector_range_m": 150, "bin_length_m": 15,
        "step_s": config["simulation"]["step_s"], "trajectory_record_count": len(trajectory_rows),
        "vehicle_count": len(trip_rows),
        "completed_vehicle_count": sum(row["arrival_s"] >= 0 for row in trip_rows),
        "unfinished_vehicle_count": sum(row["arrival_s"] < 0 for row in trip_rows),
        "throughput_vehicles": len(crossed_junction),
        "clearance_limit_reached": bool(interval_rows and interval_rows[-1]["time_s"] >= max_time_s),
        "stage_metrics": stage_metrics,
        "files": {name: name for name in ("trajectories.csv", "lane_stats.csv", "bin_stats.csv",
                                            "states.csv", "state_schema.json", "phases.csv", "intervals.csv",
                                            "minute_metrics.csv", "trips.csv", "tripinfo.xml")},
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    metadata = {
        "controller": "fixed_time",
        "demand_seed": args.seed,
        "demand_route_sha256": hashlib.sha256((demand_dir / "demand.rou.xml").read_bytes()).hexdigest(),
        "config_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
        "sumo_executable": str(Path(sumo).resolve()),
        "sumo_version": sumo_version,
        "python_version": sys.version.split()[0],
        "recorded_step_count": len(interval_rows),
        "first_recorded_time_s": interval_rows[0]["time_s"] if interval_rows else None,
        "last_recorded_time_s": interval_rows[-1]["time_s"] if interval_rows else None,
        "planned_vehicle_count": len(planned),
        "actual_departed_vehicle_count": len(trip_rows),
        "planned_stage_counts": dict(Counter(item["planned_stage"] for item in planned.values())),
    }
    (output_dir / "run_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps({"status": "PASS", "output_dir": str(output_dir),
                      "trajectory_record_count": len(trajectory_rows),
                      "state_rows": len(state_rows), "vehicle_count": len(trip_rows),
                      "unfinished_vehicle_count": summary["unfinished_vehicle_count"]}, indent=2))


if __name__ == "__main__":
    main()
