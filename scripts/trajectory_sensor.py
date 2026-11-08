"""TraCI trajectory sensor and fixed-size 293-dimensional state encoder."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LANE_INDEX = {"right": 0, "through": 1, "left": 2}


@dataclass
class Track:
    previous_speed: float | None = None
    stopped_duration_s: float = 0.0
    was_stopped: bool = False


class TrajectorySensor:
    """Read vehicles inside the configured upstream detector and aggregate them.

    SUMO reports lane position from the lane's upstream end.  For an incoming
    lane, ``distance_to_stop_line = lane_length - lane_position``.  The sensor
    keeps only ``0 <= distance < range_upstream_m`` and never queries future
    vehicle states.
    """

    def __init__(self, traci: Any, config: dict):
        self.traci = traci
        detector = config["detector"]
        state = config["state"]
        self.range_m = float(detector["range_upstream_m"])
        self.bin_length_m = float(detector["bin_length_m"])
        self.bin_count = int(detector["bin_count_per_lane"])
        self.queue_threshold = float(config["reward"]["queue_speed_threshold_m_s"])
        self.step_s = float(config["simulation"]["step_s"])
        self.lane_order = list(state["lane_order"])
        self.lane_to_sumo = {}
        for lane_name in self.lane_order:
            approach, movement = lane_name.split("_", 1)
            self.lane_to_sumo[lane_name] = f"{approach}_in_{LANE_INDEX[movement]}"
        self.sumo_to_lane = {value: key for key, value in self.lane_to_sumo.items()}
        self.tracks: dict[str, Track] = {}
        self.stop_events_by_vehicle: dict[str, int] = defaultdict(int)

    def _vehicle_record(self, vehicle_id: str, now_s: float) -> dict | None:
        vehicle = self.traci.vehicle
        lane_id = vehicle.getLaneID(vehicle_id)
        lane_name = self.sumo_to_lane.get(lane_id)
        if lane_name is None:
            self.tracks.pop(vehicle_id, None)
            return None
        lane_position = float(vehicle.getLanePosition(vehicle_id))
        lane_length = float(self.traci.lane.getLength(lane_id))
        distance = lane_length - lane_position
        if not (0.0 <= distance < self.range_m):
            self.tracks.pop(vehicle_id, None)
            return None
        speed = max(0.0, float(vehicle.getSpeed(vehicle_id)))
        track = self.tracks.setdefault(vehicle_id, Track())
        acceleration = (speed - track.previous_speed) / self.step_s if track.previous_speed is not None else 0.0
        stopped = speed <= self.queue_threshold
        new_stop_event = int(stopped and not track.was_stopped)
        if new_stop_event:
            self.stop_events_by_vehicle[vehicle_id] += 1
        if stopped:
            track.stopped_duration_s += self.step_s
        else:
            track.stopped_duration_s = 0.0
        track.previous_speed = speed
        track.was_stopped = stopped
        # The observed-speed difference is the radar-compatible estimate.
        # Direct SUMO acceleration and waiting time remain truth-only records.
        sumo_acceleration = float(vehicle.getAcceleration(vehicle_id))
        waiting_time = float(vehicle.getWaitingTime(vehicle_id))
        return {
            "time_s": now_s,
            "vehicle_id": vehicle_id,
            "lane_id": lane_id,
            "lane_name": lane_name,
            "distance_to_stop_line_m": distance,
            "speed_m_s": speed,
            "acceleration_m_s2": acceleration,
            "sumo_acceleration_m_s2": sumo_acceleration,
            "waiting_time_s": waiting_time,
            "stopped_duration_s": track.stopped_duration_s,
            "queue_status": int(stopped),
            "new_stop_event": new_stop_event,
            "bin_index": min(self.bin_count - 1, int(distance // self.bin_length_m)),
        }

    def observe(self, now_s: float, phase_group: int, green_elapsed_s: float) -> dict:
        records = []
        active = set(self.traci.vehicle.getIDList())
        for vehicle_id in sorted(active):
            record = self._vehicle_record(vehicle_id, now_s)
            if record is not None:
                records.append(record)
        for vehicle_id in list(self.tracks):
            if vehicle_id not in active:
                self.tracks.pop(vehicle_id, None)

        by_lane: dict[str, list[dict]] = defaultdict(list)
        by_bin: dict[tuple[str, int], list[dict]] = defaultdict(list)
        for record in records:
            by_lane[record["lane_name"]].append(record)
            by_bin[(record["lane_name"], record["bin_index"])].append(record)

        lane_rows = []
        for lane_name in self.lane_order:
            lane_records = by_lane[lane_name]
            lane_rows.append({
                "time_s": now_s,
                "lane_name": lane_name,
                "vehicle_count": len(lane_records),
                "queue_count": sum(item["queue_status"] for item in lane_records),
                "mean_speed_m_s": sum(item["speed_m_s"] for item in lane_records) / len(lane_records) if lane_records else 0.0,
                "sum_stopped_duration_s": sum(item["stopped_duration_s"] for item in lane_records),
            })

        bin_rows = []
        bin_features: list[float] = []
        for lane_name in self.lane_order:
            for bin_index in range(self.bin_count):
                bin_records = by_bin[(lane_name, bin_index)]
                count = len(bin_records)
                mean_speed = sum(item["speed_m_s"] for item in bin_records) / count if count else 0.0
                bin_rows.append({
                    "time_s": now_s,
                    "lane_name": lane_name,
                    "bin_index": bin_index,
                    "bin_start_m": bin_index * self.bin_length_m,
                    "bin_end_m": (bin_index + 1) * self.bin_length_m,
                    "vehicle_count": count,
                    "mean_speed_m_s": mean_speed,
                })
                bin_features.extend((float(count), mean_speed))

        lane_features = []
        for row in lane_rows:
            lane_features.extend((float(row["vehicle_count"]), float(row["queue_count"]),
                                  float(row["mean_speed_m_s"]), float(row["sum_stopped_duration_s"])))
        one_hot = [1.0 if index == int(phase_group) else 0.0 for index in range(4)]
        state = bin_features + lane_features + one_hot + [float(green_elapsed_s)]
        assert len(state) == 293, len(state)
        return {"records": records, "lane_rows": lane_rows, "bin_rows": bin_rows,
                "state": state, "queue_count": sum(row["queue_count"] for row in lane_rows),
                "vehicle_count": len(records),
                "new_stop_events": sum(item["new_stop_event"] for item in records),
                "sum_waiting_time_s": sum(item["waiting_time_s"] for item in records),
                "mean_speed_m_s": sum(item["speed_m_s"] for item in records) / len(records) if records else 0.0}

    def state_schema(self) -> list[dict]:
        """Describe every feature in the exact order returned by ``observe``."""
        schema: list[dict] = []
        for lane_name in self.lane_order:
            for bin_index in range(self.bin_count):
                for feature, unit in (("vehicle_count", "veh"), ("mean_speed_m_s", "m/s")):
                    schema.append({"index": len(schema), "lane_name": lane_name,
                                   "bin_index": bin_index, "feature": feature, "unit": unit})
        for lane_name in self.lane_order:
            for feature, unit in (("vehicle_count", "veh"), ("queue_count", "veh"),
                                  ("mean_speed_m_s", "m/s"), ("sum_stopped_duration_s", "s")):
                schema.append({"index": len(schema), "lane_name": lane_name,
                               "bin_index": None, "feature": feature, "unit": unit})
        for phase_group in range(4):
            schema.append({"index": len(schema), "lane_name": None, "bin_index": None,
                           "feature": f"phase_{phase_group}_one_hot", "unit": "binary"})
        schema.append({"index": len(schema), "lane_name": None, "bin_index": None,
                       "feature": "green_elapsed_s", "unit": "s"})
        assert len(schema) == 293
        return schema


def write_rows(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
