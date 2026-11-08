"""DQN model, fixed-scale observation normalization and replay buffer."""

from __future__ import annotations

import random

import numpy as np
import torch
from torch import nn


def normalize_state(state, speed_limit: float, max_green_s: float) -> np.ndarray:
    """Use only fixed physical scales; no validation/test statistics."""
    value = np.asarray(state, dtype=np.float32).copy()
    if value.shape != (293,):
        raise ValueError(f"Expected 293 state features, got {value.shape}")
    for lane in range(12):
        offset = lane * 20
        value[offset:offset + 20:2] /= 10.0
        value[offset + 1:offset + 20:2] /= speed_limit
        offset = 240 + lane * 4
        value[offset] /= 10.0
        value[offset + 1] /= 10.0
        value[offset + 2] /= speed_limit
        value[offset + 3] /= 10.0 * max_green_s
    value[292] /= max_green_s
    return value


class QNetwork(nn.Module):
    def __init__(self, hidden_layers: list[int]):
        super().__init__()
        sizes = [293, *hidden_layers, 2]
        layers = []
        for index in range(len(sizes) - 1):
            layers.append(nn.Linear(sizes[index], sizes[index + 1]))
            if index < len(sizes) - 2:
                layers.append(nn.ReLU())
        self.net = nn.Sequential(*layers)

    def forward(self, state):
        return self.net(state)


class ReplayBuffer:
    """Fixed-size float32 arrays; checkpoint includes every stored transition."""

    def __init__(self, capacity: int):
        if capacity < 1:
            raise ValueError("Replay capacity must be positive")
        self.capacity = capacity
        self.states = np.empty((capacity, 293), dtype=np.float32)
        self.next_states = np.empty((capacity, 293), dtype=np.float32)
        self.actions = np.empty(capacity, dtype=np.int64)
        self.rewards = np.empty(capacity, dtype=np.float32)
        self.terminals = np.empty(capacity, dtype=np.float32)
        self.position = 0
        self.size = 0

    def add(self, state, action: int, reward: float, next_state, terminal: bool) -> None:
        position = self.position
        self.states[position] = state
        self.actions[position] = action
        self.rewards[position] = reward
        self.next_states[position] = next_state
        self.terminals[position] = float(terminal)
        self.position = (position + 1) % self.capacity
        self.size = min(self.size + 1, self.capacity)

    def sample(self, batch_size: int, rng: np.random.Generator, device: torch.device):
        indices = rng.integers(0, self.size, size=batch_size)
        return (
            torch.as_tensor(self.states[indices], device=device),
            torch.as_tensor(self.actions[indices], device=device),
            torch.as_tensor(self.rewards[indices], device=device),
            torch.as_tensor(self.next_states[indices], device=device),
            torch.as_tensor(self.terminals[indices], device=device),
        )

    def state_dict(self) -> dict:
        used = self.capacity if self.size == self.capacity else self.size
        return {
            "capacity": self.capacity, "position": self.position, "size": self.size,
            "states": self.states[:used].copy(), "next_states": self.next_states[:used].copy(),
            "actions": self.actions[:used].copy(), "rewards": self.rewards[:used].copy(),
            "terminals": self.terminals[:used].copy(),
        }

    def load_state_dict(self, data: dict) -> None:
        if data["capacity"] != self.capacity:
            raise ValueError("Replay capacity changed since checkpoint")
        position = int(data["position"])
        size = int(data["size"])
        if not 0 <= position < self.capacity or not 0 <= size <= self.capacity:
            raise ValueError("Invalid replay position or size in checkpoint")
        self.position = position
        self.size = size
        used = self.capacity if self.size == self.capacity else self.size
        for name in ("states", "next_states", "actions", "rewards", "terminals"):
            getattr(self, name)[:used] = data[name]


class DQNAgent:
    def __init__(self, learning: dict, *, device: str):
        self.learning = learning
        self.device = torch.device(device)
        self.online = QNetwork(learning["hidden_layers"]).to(self.device)
        self.target = QNetwork(learning["hidden_layers"]).to(self.device)
        self.target.load_state_dict(self.online.state_dict())
        self.optimizer = torch.optim.Adam(self.online.parameters(), lr=learning["learning_rate"])
        self.replay = ReplayBuffer(int(learning["replay_capacity"]))
        self.decisions = 0
        self.updates = 0

    def epsilon(self) -> float:
        start = self.learning["exploration_initial"]
        end = self.learning["exploration_final"]
        fraction = min(1.0, self.decisions / self.learning["exploration_decay_decisions"])
        return start + (end - start) * fraction

    def select_action(self, state: np.ndarray, rng: random.Random, *, greedy: bool = False) -> int:
        if not greedy and rng.random() < self.epsilon():
            return rng.randrange(2)
        with torch.no_grad():
            tensor = torch.as_tensor(state, device=self.device).unsqueeze(0)
            return int(self.online(tensor).argmax(dim=1).item())

    def observe(self, state, action: int, reward: float, next_state, terminal: bool) -> None:
        self.replay.add(state, action, reward, next_state, terminal)
        self.decisions += 1

    def optimize(self, rng: np.random.Generator) -> float | None:
        if self.decisions < self.learning["warmup_decisions"] or self.replay.size < self.learning["batch_size"]:
            return None
        states, actions, rewards, next_states, terminals = self.replay.sample(
            self.learning["batch_size"], rng, self.device)
        q_values = self.online(states).gather(1, actions[:, None]).squeeze(1)
        with torch.no_grad():
            next_values = self.target(next_states).max(dim=1).values
            targets = rewards + self.learning["discount_per_decision"] * (1.0 - terminals) * next_values
        loss = nn.functional.smooth_l1_loss(q_values, targets)
        self.optimizer.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(self.online.parameters(), max_norm=10.0)
        self.optimizer.step()
        self.updates += 1
        if self.decisions % self.learning["target_update_decisions"] == 0:
            self.target.load_state_dict(self.online.state_dict())
        return float(loss.item())

    def state_dict(self) -> dict:
        return {
            "online": self.online.state_dict(), "target": self.target.state_dict(),
            "optimizer": self.optimizer.state_dict(), "replay": self.replay.state_dict(),
            "decisions": self.decisions, "updates": self.updates,
        }

    def load_state_dict(self, data: dict) -> None:
        self.online.load_state_dict(data["online"])
        self.target.load_state_dict(data["target"])
        self.optimizer.load_state_dict(data["optimizer"])
        self.replay.load_state_dict(data["replay"])
        self.decisions = int(data["decisions"])
        self.updates = int(data["updates"])
