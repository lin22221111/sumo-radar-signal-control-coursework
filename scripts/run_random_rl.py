"""Run one full random-policy RL episode and verify signal safety."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from rl_environment import ROOT, TrafficSignalEnv, NearStop30mTrafficSignalEnv


def check_transitions(transitions: list[dict], signals: dict) -> None:
    for row in transitions:
        before, after, elapsed = row["from_phase"], row["to_phase"], row["elapsed_s"]
        assert after == (before + 1) % 12, row
        if before % 3 == 0:
            assert signals["min_green_s"] <= elapsed <= signals["max_green_s"], row
        elif before % 3 == 1:
            assert elapsed == signals["yellow_s"], row
        else:
            assert elapsed == signals["all_red_s"], row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0, help="demand seed")
    parser.add_argument("--policy-seed", type=int, default=0, help="random action seed")
    parser.add_argument("--observation-mode", choices=("full_trajectory", "near_stop_30m"),
                        default="full_trajectory")
    parser.add_argument("--output", type=Path,
                        help="summary JSON path (default: results/rl_smoke/seed_<seed>.json)")
    args = parser.parse_args()
    rng = random.Random(args.policy_seed)
    output = args.output or ROOT / "results" / "rl_smoke" / (
        f"seed_{args.seed:04d}.json" if args.observation_mode == "full_trajectory"
        else f"near_stop_30m_seed_{args.seed:04d}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    env_type = TrafficSignalEnv if args.observation_mode == "full_trajectory" else NearStop30mTrafficSignalEnv
    with env_type() as env:
        state, info = env.reset(seed=args.seed)
        assert len(state) == env.observation_size == 293
        assert info["time_s"] == 0
        reward_total = 0.0
        decisions = 0
        ignored_requests = 0
        elapsed_intervals = []
        while True:
            action = rng.randrange(env.action_size)
            state, reward, terminated, truncated, info = env.step(action)
            assert len(state) == 293
            assert info["signal_mode"] == "green" or terminated or truncated
            assert reward <= 0
            assert info["elapsed_simulation_s"] >= 1
            assert info["time_s"] % env.config["signals"]["decision_interval_s"] == 0 or terminated or truncated
            if action == 1 and not info["action_applied"]:
                ignored_requests += 1
            elapsed_intervals.append(info["elapsed_simulation_s"])
            reward_total += reward
            decisions += 1
            if terminated or truncated:
                break
        check_transitions(env.transitions, env.config["signals"])
        assert info["collision_count"] == 0
        assert info["teleport_count"] == 0
        summary = {
            "status": "PASS" if terminated and not truncated and info["unfinished_vehicle_count"] == 0 else "INCOMPLETE",
            "demand_seed": args.seed, "policy_seed": args.policy_seed,
            "observation_mode": args.observation_mode,
            "decisions": decisions, "ignored_early_requests": ignored_requests,
            "transition_count": len(env.transitions), "reward_total": reward_total,
            "first_time_s": 0, "last_time_s": info["time_s"],
            "max_step_span_s": max(elapsed_intervals),
            "planned_vehicle_count": info["planned_vehicle_count"],
            "arrived_vehicle_count": info["arrived_vehicle_count"],
            "unfinished_vehicle_count": info["unfinished_vehicle_count"],
            "terminated": terminated, "truncated": truncated,
            "collision_count": info["collision_count"],
            "teleport_count": info["teleport_count"],
        }
        transitions = env.transitions.copy()
    output.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    output.with_name(output.stem + "_transitions.json").write_text(
        json.dumps(transitions, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if summary["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
