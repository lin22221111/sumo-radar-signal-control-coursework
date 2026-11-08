"""Evaluate trained DQN checkpoints and baselines on paired test demand seeds."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import torch

sys.dont_write_bytecode = True
from dqn_agent import DQNAgent, normalize_state
from generate_demand import generate, write_sumocfg
from rl_environment import CONFIG_PATH, ROOT, NearStop30mTrafficSignalEnv, TrafficSignalEnv
from run_baseline import run as run_baseline
from sumo_runtime import binary


def load_model(path: Path, config: dict, device: str, observation_mode: str):
    if path.name != "best.pt":
        raise ValueError(f"Independent test requires a validation-selected best.pt: {path}")
    checkpoint = torch.load(path, map_location=device, weights_only=False)
    if checkpoint.get("config_sha256") != hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest():
        raise ValueError(f"Model configuration differs from this project: {path}")
    saved_mode = checkpoint.get("observation_mode", "full_trajectory")
    if saved_mode != observation_mode:
        raise ValueError(f"Model observation mode is {saved_mode}, expected {observation_mode}: {path}")
    if checkpoint.get("smoke_run", False):
        raise ValueError(f"Smoke-run model cannot be used in independent test: {path}")
    if checkpoint.get("model_seed") != 0:
        raise ValueError(f"This paired comparison expects model seed 0: {path}")
    learning = config["learning"]
    agent = DQNAgent(learning, device=device)
    agent.online.load_state_dict(checkpoint["network"])
    agent.online.eval()
    return agent, checkpoint


def run_rl(checkpoint_path: Path, config: dict, seed: int, device: str,
           observation_mode: str) -> dict:
    agent, checkpoint = load_model(checkpoint_path, config, device, observation_mode)
    env_type = TrafficSignalEnv if observation_mode == "full_trajectory" else NearStop30mTrafficSignalEnv
    action_rng = random.Random(0)
    scale = (config["network"]["incoming_speed_limit_m_s"], config["signals"]["max_green_s"])
    with env_type(config_path=CONFIG_PATH) as env:
        state, _ = env.reset(seed=seed)
        state = normalize_state(state, *scale)
        reward_total = 0.0
        while True:
            action = agent.select_action(state, action_rng, greedy=True)
            next_state, reward, terminated, truncated, info = env.step(action)
            state = normalize_state(next_state, *scale)
            reward_total += reward
            if terminated or truncated:
                break
    return {"controller": observation_mode, "model": str(checkpoint_path),
            "demand_seed": seed, "reward_total": reward_total,
            "mean_time_loss_s": info["mean_time_loss_s"],
            "planned_vehicle_count": info["planned_vehicle_count"],
            "arrived_vehicle_count": info["arrived_vehicle_count"],
            "unfinished_vehicle_count": info["unfinished_vehicle_count"],
            "collision_count": info["collision_count"], "teleport_count": info["teleport_count"],
            "terminated": terminated, "truncated": truncated,
            "decisions": info["decision_count"], "checkpoint_episode": checkpoint.get("episode")}


def summarize(rows: list[dict], seeds: list[int]) -> dict:
    summary = {}
    for controller in sorted({row["controller"] for row in rows}):
        subset = [row for row in rows if row["controller"] == controller and row["mean_time_loss_s"] is not None]
        values = [float(row["mean_time_loss_s"]) for row in subset]
        summary[controller] = {"seed_count": len(values), "mean_time_loss_s": float(np.mean(values)),
                               "std_time_loss_s": float(np.std(values, ddof=1)) if len(values) > 1 else 0.0,
                               "unfinished_total": sum(int(row["unfinished_vehicle_count"] or 0) for row in subset)}
    by_seed = {seed: {row["controller"]: float(row["mean_time_loss_s"]) for row in rows
                      if int(row["demand_seed"]) == seed and row["mean_time_loss_s"] is not None}
               for seed in seeds}
    paired = {}
    for controller in ("full_trajectory", "near_stop_30m", "actuated", "fixed_time"):
        values = [item[controller] - item["fixed_time"] for item in by_seed.values()
                  if controller in item and "fixed_time" in item]
        if values:
            paired[controller] = {"vs_fixed_time_mean_delta_s": float(np.mean(values)),
                                  "vs_fixed_time_std_delta_s": float(np.std(values, ddof=1)) if len(values) > 1 else 0.0,
                                  "paired_seed_count": len(values)}
    ablation_values = [item["near_stop_30m"] - item["full_trajectory"]
                       for item in by_seed.values()
                       if "near_stop_30m" in item and "full_trajectory" in item]
    if ablation_values:
        paired["near_stop_30m_vs_full_trajectory"] = {
            "mean_delta_s": float(np.mean(ablation_values)),
            "std_delta_s": float(np.std(ablation_values, ddof=1)) if len(ablation_values) > 1 else 0.0,
            "paired_seed_count": len(ablation_values)}
    summary["paired_deltas"] = paired
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-model", type=Path, required=True)
    parser.add_argument("--near-model", type=Path, required=True)
    parser.add_argument("--seed-start", type=int, default=2000)
    parser.add_argument("--seed-count", type=int, default=20)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results" / "test")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    args = parser.parse_args()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if not args.full_model.is_file() or not args.near_model.is_file():
        parser.error("both --full-model and --near-model must point to best.pt")
    if args.seed_count < 1:
        parser.error("--seed-count must be positive")
    test_split = config["experiments"]["test_demand_seeds"]
    allowed = range(test_split["start"], test_split["start"] + test_split["count"])
    if any(seed not in allowed for seed in range(args.seed_start, args.seed_start + args.seed_count)):
        parser.error("test seeds must be within the configured independent test split")
    device = "cuda" if args.device == "auto" and torch.cuda.is_available() else "cpu" if args.device == "auto" else args.device
    if device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA was requested but is unavailable")
    load_model(args.full_model, config, device, "full_trajectory")
    load_model(args.near_model, config, device, "near_stop_30m")
    seeds = list(range(args.seed_start, args.seed_start + args.seed_count))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    full_model_hash = hashlib.sha256(args.full_model.read_bytes()).hexdigest()
    near_model_hash = hashlib.sha256(args.near_model.read_bytes()).hexdigest()
    manifest_path = args.output_dir / "evaluation_manifest.json"
    manifest = {"full_model": str(args.full_model.resolve()),
                "full_model_sha256": full_model_hash,
                "near_model": str(args.near_model.resolve()),
                "near_model_sha256": near_model_hash,
                "seed_start": args.seed_start, "seed_count": args.seed_count,
                "config_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest()}
    if manifest_path.is_file():
        old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old_manifest != manifest:
            parser.error(f"existing output was created with different models or test split: {manifest_path}")
    else:
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    rows = []
    results_path = args.output_dir / "test_results.csv"
    if results_path.is_file():
        with results_path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        rows = [{key: (None if value == "" or value == "None" else value) for key, value in row.items()}
                for row in rows]
    completed_seeds = {int(row["demand_seed"]) for row in rows}
    if completed_seeds:
        expected_controllers = {"fixed_time", "actuated", "full_trajectory", "near_stop_30m"}
        invalid = [seed for seed in completed_seeds
                   if {row["controller"] for row in rows if int(row["demand_seed"]) == seed} != expected_controllers]
        if invalid:
            parser.error(f"incomplete test rows for seeds {invalid}; remove the output directory and restart")

    def save_rows(current_rows):
        fields = sorted({field for row in current_rows for field in row})
        temporary = results_path.with_name(results_path.name + ".tmp")
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader(); writer.writerows(current_rows)
        temporary.replace(results_path)

    for seed in seeds:
        if seed in completed_seeds:
            print(json.dumps({"seed": seed, "status": "SKIP_ALREADY_COMPLETE"}), flush=True)
            continue
        demand_dir = ROOT / "results" / "demand" / f"seed_{seed:04d}"
        if not (demand_dir / "demand.rou.xml").is_file():
            generate(config, seed, demand_dir)
        demand_cfg = demand_dir / "demand.sumocfg"
        if not demand_cfg.is_file():
            write_sumocfg(demand_cfg, config)
        else:
            network_value = ET.parse(demand_cfg).getroot().find("./input/net-file").get("value")
            if not (demand_cfg.parent / network_value).resolve().is_file():
                write_sumocfg(demand_cfg, config)
        route_hash = hashlib.sha256((demand_dir / "demand.rou.xml").read_bytes()).hexdigest()
        for controller in ("fixed_time", "actuated"):
            output = args.output_dir / f"seed_{seed:04d}" / controller
            baseline_summary = run_baseline(config, controller, seed, demand_dir, output,
                                            binary("sumo"), summary_only=True)
            stage_metrics = baseline_summary["stage_metrics"]
            total_n = baseline_summary["completed_vehicle_count"]
            total_loss = sum(v["mean_time_loss_s"] * v["completed_vehicle_count"]
                             for v in stage_metrics.values())
            rows.append({"controller": controller, "demand_seed": seed,
                         "route_sha256": route_hash,
                         "mean_time_loss_s": total_loss / total_n if total_n else None,
                         "planned_vehicle_count": baseline_summary["vehicle_count"],
                         "arrived_vehicle_count": baseline_summary["completed_vehicle_count"],
                         "unfinished_vehicle_count": baseline_summary["unfinished_vehicle_count"],
                         "collision_count": None, "teleport_count": None,
                         "terminated": not baseline_summary["clearance_limit_reached"],
                         "truncated": baseline_summary["clearance_limit_reached"],
                         "decisions": None, "model": None})
        full_row = run_rl(args.full_model, config, seed, device, "full_trajectory")
        near_row = run_rl(args.near_model, config, seed, device, "near_stop_30m")
        full_row["route_sha256"] = route_hash
        near_row["route_sha256"] = route_hash
        rows.extend((full_row, near_row))
        completed_seeds.add(seed)
        save_rows(rows)
        print(json.dumps({"seed": seed, "completed_rows": len(rows)}), flush=True)
    summary = summarize(rows, seeds)
    report = {"status": "PASS" if len(completed_seeds) == len(seeds) and all(
        int(row["unfinished_vehicle_count"] or 0) == 0 for row in rows) else "INCOMPLETE",
              "controllers": summary}
    (args.output_dir / "test_summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"status": report["status"], "output_dir": str(args.output_dir),
                      "summary": summary}, indent=2))


if __name__ == "__main__":
    main()
