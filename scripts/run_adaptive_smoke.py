"""Exercise the minimum/maximum green safety envelope in a real SUMO run."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from build_intersection import ROOT, SCENE
from signal_controller import SignalController
from sumo_runtime import binary, load_traci, environment


def main() -> None:
    config = json.loads((ROOT / "config" / "experiment.json").read_text(encoding="utf-8"))
    signal = config["signals"]
    sumo = binary("sumo", sys.argv[1] if len(sys.argv) > 1 else None)
    traci = load_traci()
    os.environ.update(environment())
    controller = SignalController(signal["min_green_s"], signal["max_green_s"],
                                  signal["yellow_s"], signal["all_red_s"])
    traci.start([sumo, "-c", str(SCENE / "smoke.sumocfg"), "--no-step-log", "true",
                 "--collision.action", "warn", "--collision.check-junctions", "true"])
    transitions: list[tuple[int, int]] = []
    try:
        traci.trafficlight.setPhase("J", 0)
        traci.trafficlight.setPhaseDuration("J", 1000)
        last_phase = 0
        for now_s in range(300):
            # Request a switch at second 5; the minimum green must defer it.
            # Request at second 10; subsequent greens receive no requests and hit the maximum.
            requested = now_s in (5, 10)
            phase = controller.step(now_s, request_next=requested)
            if phase != last_phase:
                traci.trafficlight.setPhase("J", phase)
                traci.trafficlight.setPhaseDuration("J", 1000)
                transitions.append((now_s, phase))
                last_phase = phase
            traci.simulationStep()
            assert traci.trafficlight.getPhase("J") == phase
        assert transitions[:3] == [(10, 1), (13, 2), (14, 3)], transitions[:3]
        assert transitions[3:6] == [(74, 4), (77, 5), (78, 6)], transitions[3:6]
        assert traci.simulation.getMinExpectedNumber() == 0
        print("TraCI safety smoke: PASS (minimum 10 s, maximum 60 s, 3 s yellow, 1 s all-red)")
        print(f"Transitions: {transitions[:6]}")
    finally:
        traci.close()


if __name__ == "__main__":
    main()
