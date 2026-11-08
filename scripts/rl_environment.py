"""TraCI signal environment with a Gymnasium-style reset/step interface."""

from __future__ import annotations

import json
import hashlib
import os
import xml.etree.ElementTree as ET
import tempfile
from pathlib import Path
from sumo_runtime import binary, load_traci, environment

from generate_demand import generate, write_sumocfg
from signal_controller import SignalController
from state_ablation import NearStop30mEncoder
from trajectory_sensor import TrajectorySensor

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "experiment.json"


class TrafficSignalEnv:
    """One episode of four-phase signal control.

    Action 0 holds; action 1 requests the next phase. Only legal green
    decision points are exposed. Yellow and all-red are advanced internally.
    """

    def __init__(self, config_path: Path = CONFIG_PATH, *, sumo: str | Path | None = None,
                 demand_root: Path | None = None):
        self.config_path = Path(config_path)
        self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.demand_root = Path(demand_root) if demand_root else ROOT / "results" / "demand"
        self.sumo = binary("sumo", sumo)
        self.traci = load_traci()
        os.environ.update(environment())
        self.action_size = 2
        self.observation_size = 293
        self.running = False
        self.finished = False
        self.controller: SignalController | None = None
        self.sensor: TrajectorySensor | None = None
        self.last_observation: dict | None = None
        self.transitions: list[dict] = []
        self.seed = 0
        self.planned_count = 0
        self.arrived_count = 0
        self.decision_count = 0
        self.demand_route_sha256 = ""
        self.phase_history: list[tuple[int, int]] = []
        self.collision_count = 0
        self.teleport_count = 0
        self.trip_dir = None
        self.tripinfo_path = None
        self.mean_time_loss_s = None
        self.remaining_count = 0
        self.queue_history: list[dict] = []
        self.trip_records: list[dict] = []
        self.planned_departures: dict[str, float] = {}

    def reset(self, seed: int = 0) -> tuple[list[float], dict]:
        self.close()
        directory = self.demand_root / f"seed_{seed:04d}"
        route = directory / "demand.rou.xml"
        cfg = directory / "demand.sumocfg"
        if not route.is_file() or not cfg.is_file():
            generate(self.config, seed, directory)
        else:
            network_value = ET.parse(cfg).getroot().find("./input/net-file").get("value")
            if not (cfg.parent / network_value).resolve().is_file():
                # Demand routes copied from Windows can contain backslashes
                # in the SUMO config; keep the route and repair its local path.
                write_sumocfg(cfg, self.config)
        self.demand_route_sha256 = hashlib.sha256(route.read_bytes()).hexdigest()
        self.planned_count = len(ET.parse(route).getroot().findall("vehicle"))
        self.planned_departures = {
            item.get("id"): float(item.get("depart", "nan"))
            for item in ET.parse(route).getroot().findall("vehicle")
        }
        self.trip_dir = tempfile.TemporaryDirectory(prefix="sumo-rl-trip-")
        self.tripinfo_path = Path(self.trip_dir.name) / "tripinfo.xml"
        try:
            self.traci.start([self.sumo, "-c", str(cfg), "--no-step-log", "true",
                              "--seed", str(seed),
                              "--collision.action", "warn", "--collision.check-junctions", "true",
                              "--tripinfo-output", str(self.tripinfo_path),
                              "--tripinfo-output.write-unfinished", "true"])
            self.running = True
            signals = self.config["signals"]
            self.controller = SignalController(signals["min_green_s"], signals["max_green_s"],
                                               signals["yellow_s"], signals["all_red_s"])
            self.sensor = TrajectorySensor(self.traci, self.config)
            self.traci.trafficlight.setPhase("J", 0)
            self.traci.trafficlight.setPhaseDuration("J", 1000)
            self.seed = seed
            self.finished = False
            self.arrived_count = 0
            self.remaining_count = self.planned_count
            self.decision_count = 0
            self.transitions = []
            self.phase_history = []
            self.collision_count = 0
            self.teleport_count = 0
            self.mean_time_loss_s = None
            self.queue_history = []
            self.trip_records = []
            self.last_observation = self.sensor.observe(0, 0, 0)
            return self.last_observation["state"], self._info(0)
        except Exception:
            self.close()
            raise

    def _info(self, now: int) -> dict:
        assert self.controller is not None
        return {
            "seed": self.seed, "time_s": now,
            "phase_index": self.controller.phase_index(),
            "phase_group": self.controller.green_index,
            "signal_mode": self.controller.mode,
            "green_elapsed_s": now - self.controller.entered_at_s if self.controller.mode == "green" else 0,
            "planned_vehicle_count": self.planned_count,
            "arrived_vehicle_count": self.arrived_count,
            "remaining_vehicle_count": self.remaining_count,
            "decision_count": self.decision_count,
            "demand_route_sha256": self.demand_route_sha256,
            "collision_count": self.collision_count,
            "teleport_count": self.teleport_count,
            "mean_time_loss_s": self.mean_time_loss_s,
        }

    def step(self, action: int) -> tuple[list[float], float, bool, bool, dict]:
        if not self.running or self.finished or self.controller is None or self.sensor is None:
            raise RuntimeError("reset() required; cannot step a finished episode")
        if action not in (0, 1):
            raise ValueError("action must be 0 (hold) or 1 (request_next)")
        first = int(self.traci.simulation.getTime())
        decision_interval = int(self.config["signals"]["decision_interval_s"])
        if first % decision_interval or self.controller.mode != "green":
            raise RuntimeError("step() requires a global green decision time")
        self.decision_count += 1
        action_applied = (action == 1 and self.controller.min_green_s
                          <= first - self.controller.entered_at_s < self.controller.max_green_s)
        components = {"new_stopped_vehicle_seconds": 0.0,
                      "queue_vehicle_seconds": 0.0, "new_stop_events": 0}
        demand_end = int(self.config["simulation"]["demand_end_s"])
        limit = demand_end + int(self.config["simulation"]["clearance_max_s"])
        terminated = truncated = False

        while True:
            now = int(self.traci.simulation.getTime())
            before = self.controller.phase_index()
            green_elapsed_before = now - self.controller.entered_at_s
            phase = self.controller.step(now, request_next=(action == 1 and now == first))
            if phase != before:
                self.transitions.append({
                    "time_s": now, "from_phase": before, "to_phase": phase,
                    "elapsed_s": green_elapsed_before,
                    "reason": "action" if before % 3 == 0 and now == first and action_applied
                    else "max_green" if before % 3 == 0 else "transition",
                })
                self.traci.trafficlight.setPhase("J", phase)
                self.traci.trafficlight.setPhaseDuration("J", 1000)
            self.traci.simulationStep()
            now = int(self.traci.simulation.getTime())
            actual_phase = self.traci.trafficlight.getPhase("J")
            if actual_phase != self.controller.phase_index():
                raise RuntimeError(f"TraCI phase mismatch at {now}: {actual_phase} != {self.controller.phase_index()}")
            self.phase_history.append((now, actual_phase))
            self.collision_count += self.traci.simulation.getCollidingVehiclesNumber()
            self.teleport_count += self.traci.simulation.getStartingTeleportNumber()
            self.arrived_count += len(self.traci.simulation.getArrivedIDList())
            self.remaining_count = self.traci.simulation.getMinExpectedNumber()
            group = self.controller.green_index if self.controller.mode == "green" else -1
            green_elapsed = now - self.controller.entered_at_s if self.controller.mode == "green" else 0
            self.last_observation = self.sensor.observe(now, group, green_elapsed)
            self.queue_history.append({"time_s": now,
                                       "queue_count": self.last_observation["queue_count"],
                                       "vehicle_count": self.last_observation["vehicle_count"],
                                       "mean_speed_m_s": self.last_observation["mean_speed_m_s"]})
            queue_seconds = self.last_observation["queue_count"] * self.sensor.step_s
            components["new_stopped_vehicle_seconds"] += queue_seconds
            components["queue_vehicle_seconds"] += queue_seconds
            components["new_stop_events"] += self.last_observation["new_stop_events"]
            if now >= demand_end and self.remaining_count == 0:
                terminated = True
            elif now >= limit:
                truncated = True
            if terminated or truncated or (now > first and now % decision_interval == 0
                                             and self.controller.mode == "green"):
                break

        weights = self.config["reward"]["weights"]
        reward = -sum(weights[name] * value for name, value in components.items())
        self.finished = terminated or truncated
        if self.finished:
            self.traci.close()
            self.running = False
            trips = ET.parse(self.tripinfo_path).getroot().findall("tripinfo")
            self.trip_records = []
            stages = self.config["demand"]["stages"]
            for trip in trips:
                planned_depart = self.planned_departures.get(trip.get("id"), float("nan"))
                stage = next((item["name"] for item in stages
                              if item["start_s"] <= planned_depart < item["end_s"]), "unknown")
                self.trip_records.append({
                    "vehicle_id": trip.get("id", ""),
                    "depart_s": float(trip.get("depart", "nan")),
                    "arrival_s": float(trip.get("arrival", "nan")),
                    "duration_s": float(trip.get("duration", "nan")),
                    "waiting_time_s": float(trip.get("waitingTime", "nan")),
                    "time_loss_s": float(trip.get("timeLoss", "nan")),
                    "planned_depart_s": planned_depart,
                    "planned_stage": stage,
                    "stop_events_in_detector": self.sensor.stop_events_by_vehicle.get(trip.get("id", ""), 0),
                })
            completed = [row["time_loss_s"] for row in self.trip_records if row["arrival_s"] >= 0]
            self.mean_time_loss_s = sum(completed) / len(completed) if completed else None
        info = self._info(now)
        info.update({"action_applied": action_applied, "elapsed_simulation_s": now - first,
                     "reward_components": components,
                     "unfinished_vehicle_count": self.planned_count - self.arrived_count if self.finished else None})
        return self.last_observation["state"], reward, terminated, truncated, info

    def close(self) -> None:
        if self.running:
            self.traci.close()
            self.running = False
        if self.trip_dir is not None:
            self.trip_dir.cleanup()
            self.trip_dir = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class NearStop30mTrafficSignalEnv(TrafficSignalEnv):
    """Same SUMO dynamics and reward; expose only the 30 m policy state."""

    def reset(self, seed: int = 0) -> tuple[list[float], dict]:
        # Wrap the sensor so near-stop history updates every simulation second,
        # including seconds between policy decisions.
        full_state, info = super().reset(seed=seed)
        assert self.sensor is not None
        self.sensor = _NearStopSensor(self.sensor, NearStop30mEncoder(self.config))
        assert self.last_observation is not None
        near_state = self.sensor.encoder.encode(full_state, self.last_observation["records"])
        self.last_observation["state"] = near_state
        return near_state, info


class _NearStopSensor:
    def __init__(self, full_sensor: TrajectorySensor, encoder: NearStop30mEncoder):
        self.full_sensor = full_sensor
        self.encoder = encoder
        self.step_s = full_sensor.step_s

    def observe(self, now: int, group: int, green_elapsed: int) -> dict:
        observed = self.full_sensor.observe(now, group, green_elapsed)
        observed["state"] = self.encoder.encode(observed["state"], observed["records"])
        return observed

    @property
    def stop_events_by_vehicle(self):
        return self.full_sensor.stop_events_by_vehicle
