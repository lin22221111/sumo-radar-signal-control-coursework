"""Check paired test aggregation without SUMO or trained checkpoints."""

from __future__ import annotations

import json

from evaluate_dqn import summarize


def main():
    rows = []
    for seed, offset in ((2000, 0.0), (2001, 2.0)):
        for controller, base in (("fixed_time", 30.0), ("actuated", 27.0),
                                 ("full_trajectory", 24.0), ("near_stop_30m", 26.0)):
            rows.append({"demand_seed": str(seed), "controller": controller,
                         "mean_time_loss_s": str(base + offset),
                         "unfinished_vehicle_count": "0"})
    result = summarize(rows, [2000, 2001])
    assert result["full_trajectory"]["mean_time_loss_s"] == 25.0
    assert result["paired_deltas"]["full_trajectory"]["vs_fixed_time_mean_delta_s"] == -6.0
    assert result["paired_deltas"]["near_stop_30m_vs_full_trajectory"]["mean_delta_s"] == 2.0
    print(json.dumps({"status": "PASS", "checks": ["csv_resume_types", "paired_deltas"]}))


if __name__ == "__main__":
    main()
