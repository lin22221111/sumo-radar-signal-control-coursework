"""Boundary checks for the RL environment and signal safety executor."""

from __future__ import annotations

import json
import sys

sys.dont_write_bytecode = True
from rl_environment import TrafficSignalEnv
from run_random_rl import check_transitions


def run_policy(action: int) -> dict:
    with TrafficSignalEnv() as env:
        state, info = env.reset(seed=0)
        assert len(state) == 293
        early = forced = 0
        while True:
            elapsed_before = info["green_elapsed_s"]
            _, _, terminated, truncated, info = env.step(action)
            if action == 1 and elapsed_before < env.controller.min_green_s:
                assert not info["action_applied"]
                early += 1
            if action == 0:
                forced = sum(row["reason"] == "max_green" for row in env.transitions)
            if terminated or truncated:
                break
        check_transitions(env.transitions, env.config["signals"])
        assert terminated and not truncated
        assert info["unfinished_vehicle_count"] == 0
        assert info["collision_count"] == info["teleport_count"] == 0
        assert all(after == (before + 1) % 12 for _, before, after in
                   ((row["time_s"], row["from_phase"], row["to_phase"]) for row in env.transitions))
        return {"policy": "hold" if action == 0 else "request_next",
                "decisions": info["decision_count"], "early_requests_ignored": early,
                "max_green_switches": forced, "arrived": info["arrived_vehicle_count"],
                "transition_count": len(env.transitions)}


def main() -> None:
    hold = run_policy(0)
    request = run_policy(1)
    assert hold["max_green_switches"] > 0
    assert request["early_requests_ignored"] > 0
    print(json.dumps({"status": "PASS", "runs": [hold, request]}, indent=2))


if __name__ == "__main__":
    main()
