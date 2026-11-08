"""Train DQN on the five-stage SUMO intersection; resume at episode boundaries."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import sys
from pathlib import Path

import numpy as np
import torch

sys.dont_write_bytecode = True
from dqn_agent import DQNAgent, normalize_state
from rl_environment import CONFIG_PATH, ROOT, TrafficSignalEnv, NearStop30mTrafficSignalEnv

CHECKPOINT_VERSION = 1


def atomic_torch_save(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        torch.save(data, temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json_save(data: object, path: Path) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_csv_save(rows: list[dict], path: Path, fields: list[str]) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def rng_state(action_rng: random.Random, replay_rng: np.random.Generator) -> dict:
    return {
        "python": action_rng.getstate(),
        "numpy": replay_rng.bit_generator.state,
        "torch_cpu": torch.get_rng_state(),
        "torch_cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else None,
    }


def restore_rng(data: dict, action_rng: random.Random, replay_rng: np.random.Generator) -> None:
    action_rng.setstate(data["python"])
    replay_rng.bit_generator.state = data["numpy"]
    # Older PyTorch/checkpoint combinations can deserialize byte tensors as
    # lists or NumPy arrays. Convert explicitly so resume is version tolerant.
    cpu_state = data["torch_cpu"]
    if not isinstance(cpu_state, torch.ByteTensor):
        cpu_state = torch.as_tensor(cpu_state, dtype=torch.uint8)
    torch.set_rng_state(cpu_state.cpu())
    cuda_states = data.get("torch_cuda")
    if cuda_states is not None and torch.cuda.is_available():
        converted = []
        for state in cuda_states:
            if not isinstance(state, torch.ByteTensor):
                state = torch.as_tensor(state, dtype=torch.uint8)
            converted.append(state.cpu())
        torch.cuda.set_rng_state_all(converted)


def run_episode(env: TrafficSignalEnv, agent: DQNAgent, seed: int,
                action_rng: random.Random, replay_rng: np.random.Generator,
                *, training: bool) -> dict:
    state, _ = env.reset(seed=seed)
    scale = (env.config["network"]["incoming_speed_limit_m_s"],
             env.config["signals"]["max_green_s"])
    state = normalize_state(state, *scale)
    reward_total = 0.0
    losses = []
    while True:
        action = agent.select_action(state, action_rng, greedy=not training)
        next_state, reward, terminated, truncated, info = env.step(action)
        next_state = normalize_state(next_state, *scale)
        if training:
            # Both end conditions have no valid following action. Keep their
            # distinct labels for reporting and validation eligibility.
            agent.observe(state, action, reward, next_state, terminated or truncated)
            loss = agent.optimize(replay_rng)
            if loss is not None:
                losses.append(loss)
        reward_total += reward
        state = next_state
        if terminated or truncated:
            break
    return {
        "demand_seed": seed,
        "decisions": info["decision_count"],
        "reward_total": round(reward_total, 6),
        "mean_loss": round(float(np.mean(losses)), 8) if losses else None,
        "mean_time_loss_s": info["mean_time_loss_s"],
        "planned": info["planned_vehicle_count"],
        "arrived": info["arrived_vehicle_count"],
        "unfinished": info["unfinished_vehicle_count"],
        "collisions": info["collision_count"],
        "teleports": info["teleport_count"],
        "terminated": terminated,
        "truncated": truncated,
        "route_sha256": info["demand_route_sha256"],
    }


def validate(env: TrafficSignalEnv, agent: DQNAgent, seeds: list[int],
             action_rng: random.Random, replay_rng: np.random.Generator) -> dict:
    runs = [run_episode(env, agent, seed, action_rng, replay_rng, training=False) for seed in seeds]
    eligible = all(row["terminated"] and not row["truncated"] and
                   row["unfinished"] == row["collisions"] == row["teleports"] == 0 and
                   row["mean_time_loss_s"] is not None for row in runs)
    return {
        "eligible": eligible,
        "mean_time_loss_s": (sum(row["mean_time_loss_s"] * row["arrived"] for row in runs) /
                             sum(row["arrived"] for row in runs)) if eligible else None,
        "unfinished_total": sum(row["unfinished"] for row in runs),
        "runs": runs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-seed", type=int, required=True)
    parser.add_argument("--episodes", type=int, help="total episodes, including any completed before resume")
    parser.add_argument("--validation-every", type=int)
    parser.add_argument("--validation-count", type=int, help="first N validation seeds; use 1 for a smoke run")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--observation-mode", choices=("full_trajectory", "near_stop_30m"),
                        default="full_trajectory")
    parser.add_argument("--smoke-run", action="store_true",
                        help="allow a short near-stop integration run before the planned training")
    args = parser.parse_args()

    raw_config = args.config.read_bytes()
    config = json.loads(raw_config)
    model_seeds = config["experiments"]["training_model_seeds"]
    if args.model_seed not in model_seeds:
        parser.error(f"--model-seed must be one of {model_seeds}")
    episodes = args.episodes or config["learning"]["training_episodes_per_model_seed"]
    validation_every = args.validation_every or config["learning"]["validation_every_episodes"]
    validation_range = config["experiments"]["validation_demand_seeds"]
    validation_count = args.validation_count or validation_range["count"]
    if (episodes < 1 or validation_every < 1 or
            not 1 <= validation_count <= validation_range["count"] or
            config["experiments"]["training_demand_seeds"]["count"] < 1):
        parser.error("episodes and validation interval must be positive; validation count must fit the configured split")
    if args.observation_mode == "near_stop_30m" and not args.smoke_run:
        if (episodes != config["learning"]["training_episodes_per_model_seed"] or
                validation_every != config["learning"]["validation_every_episodes"] or
                validation_count != validation_range["count"]):
            parser.error("30 m ablation must use the configured full-model training and validation budget; use --smoke-run for a short integration check")
    device = "cuda" if args.device == "auto" and torch.cuda.is_available() else "cpu" if args.device == "auto" else args.device
    if device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA was requested but PyTorch does not detect a GPU")
    output = args.output_dir or ROOT / "results" / "dqn" / (
        f"model_seed_{args.model_seed}" if args.observation_mode == "full_trajectory"
        else f"near_stop_30m/model_seed_{args.model_seed}")
    latest = output / "latest.pt"
    if args.resume and not latest.is_file():
        parser.error(f"checkpoint not found: {latest}")
    if not args.resume and latest.exists():
        parser.error(f"output already contains a checkpoint: {latest}; use --resume or a new --output-dir")
    output.mkdir(parents=True, exist_ok=True)

    random.seed(args.model_seed)
    np.random.seed(args.model_seed)
    torch.manual_seed(args.model_seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.model_seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    action_rng = random.Random(args.model_seed)
    replay_rng = np.random.default_rng(args.model_seed)
    agent = DQNAgent(config["learning"], device=device)
    config_hash = hashlib.sha256(raw_config).hexdigest()
    source_files = ["train_dqn.py", "dqn_agent.py", "rl_environment.py", "state_ablation.py",
                    "trajectory_sensor.py", "signal_controller.py", "generate_demand.py",
                    "sumo_runtime.py"]
    source_hashes = {name: hashlib.sha256((ROOT / "scripts" / name).read_bytes()).hexdigest()
                     for name in source_files}
    network_hash = hashlib.sha256((ROOT / "scenario" / "intersection.net.xml").read_bytes()).hexdigest()
    training_range = config["experiments"]["training_demand_seeds"]
    validation_seeds = list(range(validation_range["start"], validation_range["start"] + validation_count))
    completed = 0
    history: list[dict] = []
    validations: list[dict] = []
    best_score = None
    if args.resume:
        # Checkpoints are pickle files; load only files created by this project.
        checkpoint = torch.load(latest, map_location=device, weights_only=False)
        legacy_full = args.observation_mode == "full_trajectory" and "observation_mode" not in checkpoint
        expected = {"version": CHECKPOINT_VERSION, "config_sha256": config_hash,
                    "model_seed": args.model_seed, "validation_every": validation_every,
                    "validation_seeds": validation_seeds, "source_sha256": source_hashes,
                    "network_sha256": network_hash}
        for key, value in expected.items():
            if key == "source_sha256":
                saved_sources = checkpoint.get(key, {})
                ignored = {"train_dqn.py"}
                if legacy_full:
                    # Existing 150 m checkpoints predate the new near-stop
                    # class; its addition did not change their policy path.
                    ignored.update(("state_ablation.py", "rl_environment.py"))
                elif args.observation_mode == "near_stop_30m":
                    ignored.clear()
                comparable = {name: digest for name, digest in value.items()
                              if name not in ignored}
                if any(saved_sources.get(name) != digest for name, digest in comparable.items()):
                    raise ValueError(f"Checkpoint {key} differs from the current run")
            elif checkpoint.get(key) != value:
                raise ValueError(f"Checkpoint {key} differs from the current run")
        if checkpoint.get("observation_mode", "full_trajectory") != args.observation_mode:
            raise ValueError("Checkpoint observation mode differs from the current run")
        if args.observation_mode == "near_stop_30m" and bool(checkpoint.get("smoke_run", False)) != args.smoke_run:
            raise ValueError("Checkpoint smoke-run setting differs from the current run")
        agent.load_state_dict(checkpoint["agent"])
        restore_rng(checkpoint["rng"], action_rng, replay_rng)
        completed = checkpoint["completed_episodes"]
        history = checkpoint["history"]
        validations = checkpoint["validations"]
        best_score = checkpoint["best_score"]
    if episodes < completed:
        parser.error(f"requested {episodes} episodes but checkpoint already has {completed}")

    env_type = TrafficSignalEnv if args.observation_mode == "full_trajectory" else NearStop30mTrafficSignalEnv
    with env_type(config_path=args.config) as env:
        route_hashes = {row["demand_seed"]: row["route_sha256"] for row in history}
        for result in validations:
            route_hashes.update({row["demand_seed"]: row["route_sha256"] for row in result["runs"]})
        for episode in range(completed + 1, episodes + 1):
            demand_seed = training_range["start"] + (episode - 1) % training_range["count"]
            row = run_episode(env, agent, demand_seed, action_rng, replay_rng, training=True)
            if demand_seed in route_hashes and route_hashes[demand_seed] != row["route_sha256"]:
                raise ValueError(f"Demand route changed for seed {demand_seed}")
            route_hashes[demand_seed] = row["route_sha256"]
            row.update({"episode": episode, "model_seed": args.model_seed,
                        "total_decisions": agent.decisions, "updates": agent.updates,
                        "epsilon": round(agent.epsilon(), 6)})
            history.append(row)
            if episode % validation_every == 0:
                result = validate(env, agent, validation_seeds, action_rng, replay_rng)
                for validation_row in result["runs"]:
                    seed = validation_row["demand_seed"]
                    if seed in route_hashes and route_hashes[seed] != validation_row["route_sha256"]:
                        raise ValueError(f"Validation route changed for seed {seed}")
                    route_hashes[seed] = validation_row["route_sha256"]
                result["episode"] = episode
                validations.append(result)
                score = result["mean_time_loss_s"]
                if result["eligible"] and (best_score is None or score < best_score):
                    best_score = score
                    atomic_torch_save({"version": CHECKPOINT_VERSION, "config_sha256": config_hash,
                                       "source_sha256": source_hashes, "network_sha256": network_hash,
                                       "observation_mode": args.observation_mode,
                                       "smoke_run": args.smoke_run,
                                       "model_seed": args.model_seed, "episode": episode,
                                       "validation_mean_time_loss_s": score,
                                       "network": agent.online.state_dict()}, output / "best.pt")
            checkpoint = {
                "version": CHECKPOINT_VERSION, "config_sha256": config_hash,
                "source_sha256": source_hashes, "network_sha256": network_hash,
                "observation_mode": args.observation_mode,
                "smoke_run": args.smoke_run,
                "model_seed": args.model_seed, "validation_every": validation_every,
                "validation_seeds": validation_seeds, "completed_episodes": episode,
                "agent": agent.state_dict(), "rng": rng_state(action_rng, replay_rng),
                "history": history, "validations": validations, "best_score": best_score,
                "torch_version": torch.__version__, "numpy_version": np.__version__,
            }
            atomic_torch_save(checkpoint, latest)
            atomic_csv_save(history, output / "training.csv", list(history[0]))
            atomic_json_save(validations, output / "validation.json")
            print(json.dumps({"episode": episode, "demand_seed": demand_seed,
                              "reward_total": row["reward_total"], "epsilon": row["epsilon"],
                              "unfinished": row["unfinished"], "best_validation_time_loss_s": best_score}),
                  flush=True)
    print(json.dumps({"status": "PASS", "completed_episodes": len(history),
                      "total_decisions": agent.decisions, "best_validation_time_loss_s": best_score,
                      "checkpoint": str(latest)}, indent=2))


if __name__ == "__main__":
    main()
