"""Check 30 m observation encoding without starting SUMO."""

from __future__ import annotations

import json
from unittest.mock import patch
import sys

sys.dont_write_bytecode = True
from rl_environment import CONFIG_PATH, NearStop30mTrafficSignalEnv, TrafficSignalEnv, _NearStopSensor
from state_ablation import NearStop30mEncoder


class FakeSensor:
    step_s = 1.0

    def __init__(self, observations):
        self.observations = iter(observations)

    def observe(self, *_):
        return next(self.observations)


def record(vehicle_id, lane_name, distance, speed, stopped):
    return {"vehicle_id": vehicle_id, "lane_name": lane_name,
            "distance_to_stop_line_m": distance, "speed_m_s": speed,
            "queue_status": int(stopped)}


def observation(records):
    state = [0.0] * 293
    state[0:6] = [99.0, 99.0, 99.0, 99.0, 99.0, 99.0]
    state[240:244] = [2.0, 2.0, 2.0, 40.0]
    state[288:293] = [1.0, 0.0, 0.0, 0.0, 10.0]
    return {"state": state, "records": records, "queue_count": 2,
            "new_stop_events": 0}


def main():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    far = record("far", "E_left", 30.0, 0.0, True)
    near = record("near", "E_left", 15.0, 0.0, True)
    samples = [observation([far, near]), observation([far, near]),
               observation([far]), observation([far, near])]
    sensor = _NearStopSensor(FakeSensor(samples), NearStop30mEncoder(config))
    first = sensor.observe(1, 0, 10)
    assert len(first["state"]) == 293
    assert first["state"][0:4] == [0.0, 0.0, 1.0, 0.0]
    assert first["state"][4:20] == [0.0] * 16
    assert first["state"][240:244] == [1.0, 1.0, 0.0, 1.0]
    assert first["state"][288:293] == [1.0, 0.0, 0.0, 0.0, 10.0]
    assert first["queue_count"] == 2  # common 150 m reward is unchanged
    second = sensor.observe(2, 0, 10)
    assert second["state"][243] == 2.0
    absent = sensor.observe(3, 0, 10)
    assert absent["state"][240:244] == [0.0] * 4
    reenter = sensor.observe(4, 0, 10)
    assert reenter["state"][243] == 1.0
    with patch.object(TrafficSignalEnv, "reset", return_value=([0.0] * 293, {})):
        env = NearStop30mTrafficSignalEnv.__new__(NearStop30mTrafficSignalEnv)
        env.config = config
        env.sensor = FakeSensor([observation([far, near])])
        env.last_observation = observation([far, near])
        reset_state, _ = env.reset(seed=0)
        assert reset_state[240:244] == [1.0, 1.0, 0.0, 1.0]
        assert isinstance(env.sensor, _NearStopSensor)
    print(json.dumps({"status": "PASS", "checks": ["far_bins_zero", "near_lane_summary",
                                                     "near_stop_history", "reward_unchanged"]}))


if __name__ == "__main__":
    main()
