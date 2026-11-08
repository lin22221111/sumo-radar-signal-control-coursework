"""Build the 30 m policy observation from currently observed vehicle records."""

from __future__ import annotations

from collections import defaultdict


class NearStop30mEncoder:
    """Recompute near-stop summaries each simulation second, without far history."""

    def __init__(self, config: dict):
        state = config["state"]
        detector = config["detector"]
        self.lane_order = list(state["lane_order"])
        self.near_range = float(state["near_stop_ablation_range_m"])
        self.bin_length = float(detector["bin_length_m"])
        self.bin_count = int(detector["bin_count_per_lane"])
        self.step_s = float(config["simulation"]["step_s"])
        if (len(self.lane_order) != 12 or self.bin_count != 10 or
                self.near_range != 30 or self.bin_length != 15):
            raise ValueError("30 m ablation requires 12 lanes and 10 x 15 m bins")
        self.stopped_duration: dict[str, float] = {}

    def encode(self, full_state: list[float], records: list[dict]) -> list[float]:
        if len(full_state) != 293:
            raise ValueError(f"Expected 293 features, got {len(full_state)}")
        # Rebuild every traffic feature from near-stop records. Reading full
        # bin or lane aggregates would accidentally expose 30–150 m vehicles.
        output = [0.0] * 288 + [float(value) for value in full_state[288:293]]
        nearby: dict[str, list[dict]] = defaultdict(list)
        bins: dict[tuple[str, int], list[dict]] = defaultdict(list)
        valid_lanes = set(self.lane_order)
        active_ids = set()
        for record in records:
            lane_name = record["lane_name"]
            distance = float(record["distance_to_stop_line_m"])
            if lane_name not in valid_lanes or not 0 <= distance < self.near_range:
                continue
            vehicle_id = record["vehicle_id"]
            active_ids.add(vehicle_id)
            if record["queue_status"]:
                self.stopped_duration[vehicle_id] = self.stopped_duration.get(vehicle_id, 0.0) + self.step_s
            else:
                self.stopped_duration[vehicle_id] = 0.0
            nearby[lane_name].append(record)
            bin_index = int(distance // self.bin_length)
            bins[(lane_name, bin_index)].append(record)
        self.stopped_duration = {vehicle_id: value for vehicle_id, value in self.stopped_duration.items()
                                 if vehicle_id in active_ids}
        for lane_index, lane_name in enumerate(self.lane_order):
            start = lane_index * 2 * self.bin_count
            for bin_index in range(2):
                bin_records = bins[(lane_name, bin_index)]
                count_in_bin = len(bin_records)
                offset = start + 2 * bin_index
                output[offset] = float(count_in_bin)
                output[offset + 1] = (sum(float(record["speed_m_s"]) for record in bin_records) /
                                      count_in_bin if count_in_bin else 0.0)
            lane_records = nearby[lane_name]
            count = len(lane_records)
            offset = 240 + 4 * lane_index
            output[offset:offset + 4] = [
                float(count),
                float(sum(record["queue_status"] for record in lane_records)),
                sum(float(record["speed_m_s"]) for record in lane_records) / count if count else 0.0,
                sum(self.stopped_duration[record["vehicle_id"]] for record in lane_records),
            ]
        return output
