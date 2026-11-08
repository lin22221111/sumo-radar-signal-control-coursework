"""Fixed-time and vehicle-actuated policies using one signal safety executor."""

from __future__ import annotations

from collections import deque

from signal_controller import SignalController


PHASE_LANES = (
    ("E_in_0", "E_in_1", "W_in_0", "W_in_1"),
    ("E_in_2", "W_in_2"),
    ("N_in_0", "N_in_1", "S_in_0", "S_in_1"),
    ("N_in_2", "S_in_2"),
)


class BaselineController:
    """Apply a policy request, then pass it through the common safety envelope.

    Call ``step`` before each one-second SUMO step and ``observe`` immediately
    after it.  Only observed vehicles in the configured lookback are used.
    """

    def __init__(self, signals: dict, kind: str, *, gap_s: int | None = None,
                 lookback_m: float | None = None):
        if kind not in ("fixed_time", "actuated"):
            raise ValueError(f"Unknown controller: {kind}")
        self.kind = kind
        self.safety = SignalController(signals["min_green_s"], signals["max_green_s"],
                                       signals["yellow_s"], signals["all_red_s"])
        self.green_targets = tuple(signals["fixed_green_s"])
        self.decision_interval_s = int(signals["decision_interval_s"])
        self.gap_s = int(signals["actuated_gap_s"] if gap_s is None else gap_s)
        self.extension_s = int(signals["actuated_extension_s"])
        self.lookback_m = float(signals["actuated_lookback_m"] if lookback_m is None else lookback_m)
        if not (0 < self.gap_s <= self.decision_interval_s):
            raise ValueError("gap_s must be between 1 and decision_interval_s")
        if self.lookback_m <= 0:
            raise ValueError("lookback_m must be positive")
        if self.extension_s <= 0:
            raise ValueError("actuated_extension_s must be positive")
        self.inside: set[str] = set()
        self.occupied_lanes: set[str] = set()
        self.recent_arrivals: deque[tuple[int, str]] = deque()
        self.transition_log: list[dict] = []
        self.decision_log: list[dict] = []

    def observe(self, traci, now_s: int) -> None:
        if self.kind != "actuated":
            return
        current: set[str] = set()
        occupied: set[str] = set()
        for lanes in PHASE_LANES:
            for lane_id in lanes:
                length = traci.lane.getLength(lane_id)
                for vehicle_id in traci.lane.getLastStepVehicleIDs(lane_id):
                    distance = length - traci.vehicle.getLanePosition(vehicle_id)
                    if 0 <= distance < self.lookback_m:
                        current.add(vehicle_id)
                        occupied.add(lane_id)
                        if vehicle_id not in self.inside:
                            self.recent_arrivals.append((now_s, lane_id))
        self.inside = current
        self.occupied_lanes = occupied
        while self.recent_arrivals and self.recent_arrivals[0][0] < now_s - self.gap_s:
            self.recent_arrivals.popleft()

    def step(self, now_s: int) -> int:
        safety = self.safety
        previous = safety.phase_index()
        elapsed = now_s - safety.entered_at_s
        request = False
        if safety.mode == "green":
            if self.kind == "fixed_time":
                request = elapsed >= self.green_targets[safety.green_index]
            elif now_s % self.decision_interval_s == 0 and elapsed >= safety.min_green_s:
                active_lanes = PHASE_LANES[safety.green_index]
                occupied = any(lane in active_lanes for lane in self.occupied_lanes)
                recent = any(lane in active_lanes for _, lane in self.recent_arrivals)
                request = not (occupied and recent)
                self.decision_log.append({"time_s": now_s, "phase_group": safety.green_index,
                                          "green_elapsed_s": elapsed, "occupied": occupied,
                                          "recent_arrival": recent, "request_next": request})
        phase = safety.step(now_s, request_next=request)
        if phase != previous:
            self.transition_log.append({"time_s": now_s, "from_phase": previous,
                                        "to_phase": phase, "green_elapsed_s": elapsed,
                                        "reason": "max_green" if previous % 3 == 0 and elapsed >= safety.max_green_s
                                        else "policy" if previous % 3 == 0 else "transition"})
        return phase

    def parameters(self) -> dict:
        return {"controller": self.kind, "fixed_green_s": self.green_targets,
                "min_green_s": self.safety.min_green_s, "max_green_s": self.safety.max_green_s,
                "yellow_s": self.safety.yellow_s, "all_red_s": self.safety.all_red_s,
                "decision_interval_s": self.decision_interval_s,
                "actuated_gap_s": self.gap_s, "actuated_extension_s": self.extension_s,
                "actuated_lookback_m": self.lookback_m}
