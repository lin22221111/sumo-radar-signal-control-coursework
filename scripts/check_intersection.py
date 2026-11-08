"""Check generated network, signal program, and optionally run SUMO smoke test."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
from build_intersection import APPROACHES, MOVEMENTS, PHASE_GROUPS, ROOT, SCENE
from signal_controller import SignalController
from sumo_runtime import binary, environment


def check_plain() -> None:
    config = json.loads((ROOT / "config" / "experiment.json").read_text(encoding="utf-8"))
    edges = ET.parse(SCENE / "intersection.edg.xml").getroot()
    edge_map = {edge.get("id"): edge for edge in edges}
    assert len(edge_map) == 8
    for side in APPROACHES:
        assert edge_map[f"{side}_in"].get("numLanes") == "3"
        assert edge_map[f"{side}_out"].get("numLanes") == "2"
    connections = list(ET.parse(SCENE / "intersection.con.xml").getroot())
    assert len(connections) == 12
    for c in connections:
        side = c.get("from").split("_")[0]
        movement = MOVEMENTS[int(c.get("fromLane"))]
        target = config["network"]["turn_destination_by_approach"][side][movement]
        assert c.get("to") == f"{target}_out"
        assert c.get("toLane") == ("1" if movement == "left" else "0")
    phases = list(ET.parse(SCENE / "intersection.tll.xml").getroot().find("tlLogic"))
    assert len(phases) == 12
    config_signals = config["signals"]
    expected_cycle = sum(config_signals["fixed_green_s"]) + len(PHASE_GROUPS) * (
        config_signals["yellow_s"] + config_signals["all_red_s"])
    assert sum(int(p.get("duration")) for p in phases) == expected_cycle
    assert all(len(p.get("state")) == 12 for p in phases)
    mapping = json.loads((SCENE / "signal_links.json").read_text(encoding="utf-8"))
    assert sorted(mapping.values()) == list(range(12))
    for group, members in enumerate(PHASE_GROUPS):
        green = phases[3 * group].get("state")
        allowed = {mapping[f"{side}_{movement}"] for side, movement in members}
        assert {i for i, char in enumerate(green) if char == "G"} == allowed
        assert phases[3 * group + 1].get("state") == green.replace("G", "y")
        assert phases[3 * group + 2].get("state") == "r" * 12
    # A pure logic check for minimum green, yellow, all-red, and maximum green.
    guard = SignalController(10, 60, 3, 1)
    for t in range(10):
        assert guard.step(t, request_next=True) == 0
    assert guard.step(10, request_next=True) == 1
    assert guard.step(13) == 2
    assert guard.step(14) == 3
    assert guard.step(74) == 4  # Maximum green forces yellow.
    print(f"Plain network and safety logic: PASS (12 movements, 12 signal phases, {expected_cycle} s fixed cycle)")


def check_compiled() -> None:
    path = SCENE / "intersection.net.xml"
    if not path.exists():
        raise SystemExit("Compiled network missing; run build_intersection.py with netconvert first")
    root = ET.parse(path).getroot()
    edges = {edge.get("id"): edge for edge in root.findall("edge") if not edge.get("id", "").startswith(":" )}
    assert len(edges) == 8
    for side in APPROACHES:
        assert len(edges[f"{side}_in"].findall("lane")) == 3
        assert len(edges[f"{side}_out"].findall("lane")) == 2
        incoming_length = float(edges[f"{side}_in"].find("lane").get("length"))
        assert incoming_length >= 150, f"{side} incoming edge is shorter than the radar range"
    controlled = [c for c in root.findall("connection") if c.get("tl") == "J"]
    assert len(controlled) == 12
    assert sorted(int(c.get("linkIndex")) for c in controlled) == list(range(12))
    expected = {(c.get("from"), c.get("to"), c.get("fromLane"), c.get("toLane"))
                for c in ET.parse(SCENE / "intersection.con.xml").getroot()}
    actual = {(c.get("from"), c.get("to"), c.get("fromLane"), c.get("toLane"))
              for c in controlled}
    assert actual == expected
    mapping = json.loads((SCENE / "signal_links.json").read_text(encoding="utf-8"))
    for c in controlled:
        movement = MOVEMENTS[int(c.get("fromLane"))]
        side = c.get("from").split("_")[0]
        assert int(c.get("linkIndex")) == mapping[f"{side}_{movement}"]
    programs = [p for p in root.findall("tlLogic") if p.get("id") == "J"]
    assert len(programs) == 1
    assert [p.get("state") for p in programs[0].findall("phase")] == [p.get("state") for p in
            ET.parse(SCENE / "intersection.tll.xml").getroot().find("tlLogic")]
    print("Compiled network: PASS")


def run_sumo(sumo: str) -> None:
    with tempfile.TemporaryDirectory(prefix="sumo-smoke-") as temp_dir:
        trip_path = Path(temp_dir) / "smoke.tripinfo.xml"
        result = subprocess.run([sumo, "-c", "smoke.sumocfg", "--tripinfo-output", str(trip_path),
                                 "--duration-log.statistics", "true", "--no-step-log", "true"],
                                cwd=SCENE, env=environment(), text=True, capture_output=True)
        if result.returncode:
            raise SystemExit(f"SUMO smoke failed:\n{result.stdout}\n{result.stderr}")
        trips = ET.parse(trip_path).getroot().findall("tripinfo")
        assert len(trips) == 12, f"Expected 12 completed trips, got {len(trips)}"
        assert {trip.get("id") for trip in trips} == {f"{side}_{movement}" for side in APPROACHES
                                                   for movement in ("left", "through", "right")}
        assert all(float(trip.get("arrival")) < 500 for trip in trips)
    print("SUMO smoke: PASS (12/12 routes completed)")


def main() -> None:
    check_plain()
    check_compiled()
    run_sumo(binary("sumo", sys.argv[1] if len(sys.argv) > 1 else None))


if __name__ == "__main__":
    main()
