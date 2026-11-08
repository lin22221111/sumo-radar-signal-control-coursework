"""Safety envelope for future actuated and RL control, independent of policy."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SignalController:
    min_green_s: int
    max_green_s: int
    yellow_s: int
    all_red_s: int
    phase_count: int = 4
    green_index: int = 0
    mode: str = "green"
    entered_at_s: int = 0

    def phase_index(self) -> int:
        return 3 * self.green_index + {"green": 0, "yellow": 1, "all_red": 2}[self.mode]

    def step(self, now_s: int, request_next: bool = False) -> int:
        elapsed = now_s - self.entered_at_s
        if elapsed < 0:
            raise ValueError("Simulation time must be nondecreasing")
        if self.mode == "green":
            if elapsed >= self.max_green_s or (request_next and elapsed >= self.min_green_s):
                self.mode = "yellow"
                self.entered_at_s = now_s
        elif self.mode == "yellow" and elapsed >= self.yellow_s:
            self.mode = "all_red"
            self.entered_at_s = now_s
        elif self.mode == "all_red" and elapsed >= self.all_red_s:
            self.green_index = (self.green_index + 1) % self.phase_count
            self.mode = "green"
            self.entered_at_s = now_s
        return self.phase_index()

    @property
    def can_request_next(self) -> bool:
        return self.mode == "green"
