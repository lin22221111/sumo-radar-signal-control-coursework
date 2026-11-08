"""CPU checks for DQN training and exact episode-boundary recovery; no SUMO required."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

sys.dont_write_bytecode = True
import train_dqn
from dqn_agent import ReplayBuffer, normalize_state


class FakeEnv:
    def __init__(self, config_path: Path):
        self.config = json.loads(config_path.read_text(encoding="utf-8"))
        self.seed = 0
        self.steps = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def reset(self, seed: int):
        self.seed = seed
        self.steps = 0
        return [0.0] * 293, {}

    def step(self, action: int):
        self.steps += 1
        state = [0.0] * 293
        state[0] = float(self.steps)
        info = {
            "decision_count": self.steps,
            "mean_time_loss_s": float(self.seed % 10 + action),
            "planned_vehicle_count": 1,
            "arrived_vehicle_count": 1,
            "unfinished_vehicle_count": 0,
            "collision_count": 0,
            "teleport_count": 0,
            "demand_route_sha256": f"fake-route-{self.seed}",
        }
        return state, float(-action - self.steps), self.steps == 3, False, info


def run(config: Path, output: Path, episodes: int, resume: bool = False) -> dict:
    args = ["train_dqn.py", "--model-seed", "0", "--episodes", str(episodes),
            "--validation-every", "1", "--validation-count", "1",
            "--device", "cpu", "--config", str(config), "--output-dir", str(output)]
    if resume:
        args.append("--resume")
    with patch.object(sys, "argv", args), patch.object(train_dqn, "TrafficSignalEnv", FakeEnv):
        train_dqn.main()
    return torch.load(output / "latest.pt", map_location="cpu", weights_only=False)


def main() -> None:
    config = json.loads(train_dqn.CONFIG_PATH.read_text(encoding="utf-8"))
    config["learning"].update({"hidden_layers": [8, 8], "replay_capacity": 16,
                               "batch_size": 2, "warmup_decisions": 2,
                               "target_update_decisions": 2})
    sample = np.zeros(293, dtype=np.float32)
    sample[288] = 1.0
    sample[292] = 30.0
    normalized = normalize_state(sample, 13.89, 60)
    assert normalized[288] == 1.0 and normalized[292] == 0.5
    replay = ReplayBuffer(4)
    for index in range(6):
        replay.add(sample + index, index % 2, -index, sample + index + 1, index == 5)
    restored = ReplayBuffer(4)
    restored.load_state_dict(replay.state_dict())
    assert restored.position == replay.position and restored.size == replay.size
    assert np.array_equal(restored.states, replay.states)
    assert np.array_equal(restored.terminals, replay.terminals)

    with tempfile.TemporaryDirectory(prefix="sumo-dqn-check-") as directory:
        root = Path(directory)
        config_path = root / "experiment.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        full = run(config_path, root / "full", 3)
        partial = run(config_path, root / "resumed", 2)
        assert partial["completed_episodes"] == 2
        resumed = run(config_path, root / "resumed", 3, resume=True)
        assert resumed["completed_episodes"] == full["completed_episodes"] == 3
        assert resumed["history"] == full["history"]
        assert resumed["validations"] == full["validations"]
        assert resumed["agent"]["decisions"] == full["agent"]["decisions"]
        for name in ("online", "target"):
            for key, tensor in full["agent"][name].items():
                assert torch.equal(tensor, resumed["agent"][name][key]), (name, key)
        assert np.array_equal(full["agent"]["replay"]["states"],
                              resumed["agent"]["replay"]["states"])
        for key, values in full["agent"]["optimizer"]["state"].items():
            for field, tensor in values.items():
                assert torch.equal(tensor, resumed["agent"]["optimizer"]["state"][key][field])
    print(json.dumps({"status": "PASS", "checks": ["normalization", "replay_restore",
                                                     "checkpoint_resume_matches_uninterrupted"]}))


if __name__ == "__main__":
    main()
