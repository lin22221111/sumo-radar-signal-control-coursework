"""Replay selected best.pt policies to save queues, trips, and signal phases."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import torch

from dqn_agent import DQNAgent, normalize_state
from rl_environment import CONFIG_PATH, ROOT, NearStop30mTrafficSignalEnv, TrafficSignalEnv


def save_rows(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run_model(path: Path, mode: str, seed: int, config: dict, destination: Path, expected: dict):
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    if checkpoint.get("observation_mode", "full_trajectory") != mode:
        raise ValueError(f"Wrong observation mode: {path}")
    if checkpoint.get("config_sha256") != hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest():
        raise ValueError(f"Model config differs: {path}")
    agent = DQNAgent(config["learning"], device="cpu")
    agent.online.load_state_dict(checkpoint["network"])
    agent.online.eval()
    env_type = TrafficSignalEnv if mode == "full_trajectory" else NearStop30mTrafficSignalEnv
    with env_type() as env:
        state, _ = env.reset(seed=seed)
        while True:
            state = normalize_state(state, config["network"]["incoming_speed_limit_m_s"],
                                    config["signals"]["max_green_s"])
            action = agent.select_action(state, None, greedy=True)
            state, _, terminated, truncated, info = env.step(action)
            if terminated or truncated:
                break
        expected_route = expected.get("route_sha256")
        if expected_route is not None and info["demand_route_sha256"] != expected_route:
            raise ValueError(f"Demand route changed for seed {seed}")
        if expected.get("arrived_vehicle_count") is not None and int(info["arrived_vehicle_count"]) != int(expected["arrived_vehicle_count"]):
            raise ValueError(f"Replay arrivals differ for seed {seed}, {mode}")
        if expected.get("mean_time_loss_s") is not None and abs(float(info["mean_time_loss_s"]) - float(expected["mean_time_loss_s"])) > 1e-6:
            raise ValueError(f"Replay timeLoss differs for seed {seed}, {mode}")
        save_rows(destination / "intervals.csv", env.queue_history)
        save_rows(destination / "trips.csv", env.trip_records)
        save_rows(destination / "phases.csv", [
            {"time_s": time_s, "phase_index": phase_index}
            for time_s, phase_index in env.phase_history
        ])
        save_rows(destination / "phase_transitions.csv", env.transitions)
    print(json.dumps({"seed": seed, "controller": mode, "status": "PASS"}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-root", type=Path, default=ROOT / "results" / "test" / "model_seed_0_comparison")
    parser.add_argument("--full-model", type=Path, required=True)
    parser.add_argument("--near-model", type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    with (args.test_root / "test_results.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        mode = row["controller"]
        if mode not in ("full_trajectory", "near_stop_30m"):
            continue
        seed = int(row["demand_seed"])
        destination = args.test_root / f"seed_{seed:04d}" / mode
        path = args.full_model if mode == "full_trajectory" else args.near_model
        trips_path = destination / "trips.csv"
        intervals_path = destination / "intervals.csv"
        phase_path = destination / "phases.csv"
        transitions_path = destination / "phase_transitions.csv"
        if (trips_path.is_file() and intervals_path.is_file()
                and phase_path.is_file() and transitions_path.is_file()):
            with trips_path.open(newline="", encoding="utf-8") as handle:
                if "stop_events_in_detector" in (csv.DictReader(handle).fieldnames or []):
                    continue
        run_model(path, mode, seed, config, destination, row)


if __name__ == "__main__":
    main()
