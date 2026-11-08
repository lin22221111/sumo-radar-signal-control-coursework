"""Run a reproducible fixed-time or actuated baseline with TraCI metrics."""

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
from baseline_controllers import BaselineController
from trajectory_sensor import TrajectorySensor, write_rows
from sumo_runtime import binary, load_traci, environment


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "experiment.json"


def parse_tripinfo(path: Path) -> list[dict]:
    root = ET.parse(path).getroot()
    return [{
        "vehicle_id": item.get("id", ""),
        "depart_s": float(item.get("depart", "nan")),
        "arrival_s": float(item.get("arrival", "nan")),
        "duration_s": float(item.get("duration", "nan")),
        "waiting_time_s": float(item.get("waitingTime", "nan")),
        "time_loss_s": float(item.get("timeLoss", "nan")),
        "route_length_m": float(item.get("routeLength", "nan")),
        "depart_delay_s": float(item.get("departDelay", "nan")),
        "depart_lane": item.get("departLane", ""),
    } for item in root.findall("tripinfo")]


def planned_departures(path: Path, stages: list[dict]) -> dict[str, dict]:
    planned = {}
    for item in ET.parse(path).getroot().findall("vehicle"):
        depart = float(item.get("depart"))
        stage = next(s["name"] for s in stages if s["start_s"] <= depart < s["end_s"])
        planned[item.get("id")] = {"planned_depart_s": depart, "planned_stage": stage}
    return planned


def run(config: dict, controller_name: str, seed: int, demand_dir: Path, output_dir: Path, sumo: str,
        *, summary_only: bool = False, gap_s: int | None = None,
        lookback_m: float | None = None) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    traci = load_traci()
    os.environ.update(environment())
    tripinfo_path = output_dir / "tripinfo.xml"
    command = [sumo, "-c", str(demand_dir / "demand.sumocfg"), "--no-step-log", "true",
               "--seed", str(seed),
               "--collision.action", "warn", "--collision.check-junctions", "true",
               "--tripinfo-output", str(tripinfo_path), "--tripinfo-output.write-unfinished", "true"]
    traci.start(command)
    sumo_version = traci.getVersion()[1]
    controller = BaselineController(config["signals"], controller_name,
                                    gap_s=gap_s, lookback_m=lookback_m)
    sensor = TrajectorySensor(traci, config)
    trajectory_rows: list[dict] = []
    lane_rows: list[dict] = []
    bin_rows: list[dict] = []
    state_rows: list[dict] = []
    interval_rows: list[dict] = []
    phase_rows: list[dict] = []
    crossed: set[str] = set()
    max_time = int(config["simulation"]["demand_end_s"] + config["simulation"]["clearance_max_s"])
    last_phase = -1
    try:
        while traci.simulation.getMinExpectedNumber() > 0 and traci.simulation.getTime() < max_time:
            now = int(traci.simulation.getTime())
            if controller_name == "actuated":
                controller.observe(traci, now)
            phase_before = controller.step(now)
            if phase_before != last_phase:
                traci.trafficlight.setPhase("J", phase_before)
                traci.trafficlight.setPhaseDuration("J", 1000)
                last_phase = phase_before
            traci.simulationStep()
            now = int(traci.simulation.getTime())
            phase_index = int(traci.trafficlight.getPhase("J"))
            phase_group = phase_index // 3 if phase_index % 3 == 0 else -1
            green_elapsed = max(0, now - controller.safety.entered_at_s) if phase_index % 3 == 0 else 0
            observed = sensor.observe(now, phase_group, green_elapsed)
            if not summary_only:
                trajectory_rows.extend(observed["records"])
                lane_rows.extend(observed["lane_rows"])
                bin_rows.extend(observed["bin_rows"])
                state_rows.append({"time_s": now, **{f"state_{i:03d}": x for i, x in enumerate(observed["state"])}})
            crossed_this_step = 0
            for vehicle_id in traci.vehicle.getIDList():
                if vehicle_id not in crossed and traci.vehicle.getRoadID(vehicle_id).endswith("_out"):
                    crossed.add(vehicle_id)
                    crossed_this_step += 1
            arrived = len(traci.simulation.getArrivedIDList())
            phase_rows.append({"time_s": now, "phase_index": phase_index,
                               "phase_group": phase_group, "green_elapsed_s": green_elapsed,
                               "signal_state": traci.trafficlight.getRedYellowGreenState("J"),
                               "throughput_vehicles": crossed_this_step,
                               "arrived_vehicles": arrived})
            interval_rows.append({"time_s": now, "vehicle_count": observed["vehicle_count"],
                                  "queue_count": observed["queue_count"],
                                  "mean_speed_m_s": observed["mean_speed_m_s"],
                                  "sum_waiting_time_s_truth": observed["sum_waiting_time_s"],
                                  "new_stop_events": observed["new_stop_events"],
                                  "stopped_vehicle_seconds": observed["queue_count"] * config["simulation"]["step_s"],
                                  "throughput_vehicles": crossed_this_step,
                                  "arrived_vehicles": arrived})
    finally:
        traci.close()

    trips = parse_tripinfo(tripinfo_path)
    planned = planned_departures(demand_dir / "demand.rou.xml", config["demand"]["stages"])
    for row in trips:
        row.update(planned[row["vehicle_id"]])
        row["stop_events_in_detector"] = sensor.stop_events_by_vehicle.get(row["vehicle_id"], 0)
    assert set(planned) == {row["vehicle_id"] for row in trips}

    stage_metrics = {}
    for stage in config["demand"]["stages"]:
        name = stage["name"]
        window = [row for row in interval_rows if stage["start_s"] < row["time_s"] <= stage["end_s"]]
        stage_trips = [row for row in trips if row["planned_stage"] == name]
        complete = [row for row in stage_trips if row["arrival_s"] >= 0]
        stage_metrics[name] = {
            "start_s": stage["start_s"], "end_s": stage["end_s"],
            "planned_vehicle_count": len(stage_trips), "completed_vehicle_count": len(complete),
            "unfinished_vehicle_count": len(stage_trips) - len(complete),
            "mean_queue_vehicles": sum(row["queue_count"] for row in window) / len(window) if window else 0.0,
            "max_queue_vehicles": max((row["queue_count"] for row in window), default=0),
            "throughput_vehicles_by_crossing_time": sum(row["throughput_vehicles"] for row in window),
            "mean_detector_speed_m_s": sum(row["mean_speed_m_s"] for row in window) / len(window) if window else 0.0,
            "new_stop_events_in_stage": sum(row["new_stop_events"] for row in window),
            "stopped_vehicle_seconds_in_stage": sum(row["stopped_vehicle_seconds"] for row in window),
            "mean_time_loss_s": sum(row["time_loss_s"] for row in complete) / len(complete) if complete else 0.0,
            "mean_waiting_time_s": sum(row["waiting_time_s"] for row in complete) / len(complete) if complete else 0.0,
            "mean_travel_time_s": sum(row["duration_s"] for row in complete) / len(complete) if complete else 0.0,
            "mean_stop_events_in_detector_per_vehicle": sum(row["stop_events_in_detector"] for row in complete) / len(complete) if complete else 0.0,
        }

    if not summary_only:
        write_rows(output_dir / "trajectories.csv", trajectory_rows,
               ["time_s", "vehicle_id", "lane_id", "lane_name", "distance_to_stop_line_m", "speed_m_s",
                "acceleration_m_s2", "sumo_acceleration_m_s2", "waiting_time_s", "stopped_duration_s",
                "queue_status", "new_stop_event", "bin_index"])
        write_rows(output_dir / "lane_stats.csv", lane_rows,
               ["time_s", "lane_name", "vehicle_count", "queue_count", "mean_speed_m_s", "sum_stopped_duration_s"])
        write_rows(output_dir / "bin_stats.csv", bin_rows,
               ["time_s", "lane_name", "bin_index", "bin_start_m", "bin_end_m", "vehicle_count", "mean_speed_m_s"])
        write_rows(output_dir / "states.csv", state_rows, ["time_s"] + [f"state_{i:03d}" for i in range(293)])
        (output_dir / "state_schema.json").write_text(json.dumps(sensor.state_schema(), indent=2), encoding="utf-8")
    write_rows(output_dir / "intervals.csv", interval_rows,
               ["time_s", "vehicle_count", "queue_count", "mean_speed_m_s", "sum_waiting_time_s_truth",
                "new_stop_events", "stopped_vehicle_seconds", "throughput_vehicles", "arrived_vehicles"])
    write_rows(output_dir / "phases.csv", phase_rows,
               ["time_s", "phase_index", "phase_group", "green_elapsed_s", "signal_state",
                "throughput_vehicles", "arrived_vehicles"])
    write_rows(output_dir / "trips.csv", trips,
               ["vehicle_id", "depart_s", "arrival_s", "duration_s", "waiting_time_s", "time_loss_s",
                "route_length_m", "depart_delay_s", "depart_lane", "planned_depart_s", "planned_stage",
                "stop_events_in_detector"])
    if controller.decision_log:
        write_rows(output_dir / "controller_decisions.csv", controller.decision_log,
                   ["time_s", "phase_group", "green_elapsed_s", "occupied", "recent_arrival", "request_next"])
    write_rows(output_dir / "phase_transitions.csv", controller.transition_log,
               ["time_s", "from_phase", "to_phase", "green_elapsed_s", "reason"])
    files = ["trajectories.csv", "lane_stats.csv", "bin_stats.csv", "states.csv", "state_schema.json",
             "intervals.csv", "phases.csv", "trips.csv", "tripinfo.xml", "phase_transitions.csv"]
    if controller.decision_log:
        files.append("controller_decisions.csv")
    summary = {
        "controller": controller_name, "demand_seed": seed, "state_dimension": 293,
        "detector_range_m": 150, "bin_length_m": 15, "step_s": config["simulation"]["step_s"],
        "trajectory_record_count": len(trajectory_rows) if not summary_only else None,
        "state_rows": len(state_rows) if not summary_only else len(interval_rows),
        "vehicle_count": len(trips), "completed_vehicle_count": sum(row["arrival_s"] >= 0 for row in trips),
        "unfinished_vehicle_count": sum(row["arrival_s"] < 0 for row in trips),
        "throughput_vehicles": len(crossed), "clearance_limit_reached": bool(interval_rows and interval_rows[-1]["time_s"] >= max_time),
        "controller_parameters": controller.parameters(), "stage_metrics": stage_metrics,
        "summary_only": summary_only,
        "phase_transition_count": len(controller.transition_log),
        "files": {name: name for name in files},
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    metadata = {
        "controller": controller_name, "demand_seed": seed,
        "demand_route_sha256": hashlib.sha256((demand_dir / "demand.rou.xml").read_bytes()).hexdigest(),
        "config_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
        "sumo_executable": str(Path(sumo).resolve()), "sumo_version": sumo_version,
        "python_version": sys.version.split()[0], "planned_vehicle_count": len(planned),
        "actual_departed_vehicle_count": len(trips), "planned_stage_counts": dict(Counter(item["planned_stage"] for item in planned.values())),
    }
    (output_dir / "run_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", choices=("fixed_time", "actuated"), required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--demand-dir", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--sumo", type=Path)
    parser.add_argument("--summary-only", action="store_true", help="save metrics without large trajectory files")
    parser.add_argument("--gap-s", type=int, help="actuated gap override for validation")
    parser.add_argument("--lookback-m", type=float, help="actuated detector range override for validation")
    args = parser.parse_args()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    demand_dir = args.demand_dir or ROOT / "results" / "demand" / f"seed_{args.seed:04d}"
    output_dir = args.output_dir or ROOT / "results" / "baseline" / f"seed_{args.seed:04d}" / args.controller
    if not (demand_dir / "demand.rou.xml").is_file():
        raise SystemExit(f"Demand file not found: {demand_dir / 'demand.rou.xml'}; run generate_demand.py first")
    sumo = binary("sumo", args.sumo)
    summary = run(config, args.controller, args.seed, demand_dir, output_dir, sumo,
                  summary_only=args.summary_only, gap_s=args.gap_s,
                  lookback_m=args.lookback_m)
    print(json.dumps({"status": "PASS", "controller": args.controller, "output_dir": str(output_dir),
                      "vehicle_count": summary["vehicle_count"], "unfinished_vehicle_count": summary["unfinished_vehicle_count"],
                      "throughput_vehicles": summary["throughput_vehicles"],
                      "phase_transition_count": summary["phase_transition_count"]}, indent=2))


if __name__ == "__main__":
    main()
