"""Build the four-arm SUMO network and a deterministic stage-2 smoke scenario."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from sumo_runtime import binary, environment


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "experiment.json"
SCENE = ROOT / "scenario"
APPROACHES = ("E", "W", "N", "S")
PHASE_GROUPS = (
    (("E", "through"), ("E", "right"), ("W", "through"), ("W", "right")),
    (("E", "left"), ("W", "left")),
    (("N", "through"), ("N", "right"), ("S", "through"), ("S", "right")),
    (("N", "left"), ("S", "left")),
)
MOVEMENTS = ("right", "through", "left")  # SUMO lane index: 0 is rightmost.


def write_xml(path: Path, root: ET.Element) -> None:
    ET.indent(root, space="  ")
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")


def make_inputs(config: dict) -> None:
    SCENE.mkdir(parents=True, exist_ok=True)
    network = config["network"]
    signal = config["signals"]
    length = network["incoming_length_m"]
    coordinates = {"E": (length, 0), "W": (-length, 0), "N": (0, length), "S": (0, -length)}

    nodes = ET.Element("nodes")
    ET.SubElement(nodes, "node", id="J", x="0", y="0", type="traffic_light")
    for side, (x, y) in coordinates.items():
        ET.SubElement(nodes, "node", id=side, x=str(x), y=str(y), type="dead_end")
    write_xml(SCENE / "intersection.nod.xml", nodes)

    edges = ET.Element("edges")
    for side in APPROACHES:
        ET.SubElement(edges, "edge", id=f"{side}_in", **{"from": side, "to": "J"},
                      numLanes=str(network["incoming_lanes_per_approach"]),
                      speed=str(network["incoming_speed_limit_m_s"]))
        ET.SubElement(edges, "edge", id=f"{side}_out", **{"from": "J", "to": side},
                      numLanes=str(network["outgoing_lanes_per_approach"]),
                      speed=str(network["outgoing_speed_limit_m_s"]))
    write_xml(SCENE / "intersection.edg.xml", edges)

    connections = ET.Element("connections")
    for side in APPROACHES:
        targets = network["turn_destination_by_approach"][side]
        for lane, movement in enumerate(MOVEMENTS):
            target = targets[movement]
            # Dedicated movement lanes. Exit lane choice is fixed and checked after netconvert.
            exit_lane = 1 if movement == "left" else 0
            ET.SubElement(connections, "connection", **{
                "from": f"{side}_in", "to": f"{target}_out",
                "fromLane": str(lane), "toLane": str(exit_lane),
                "tl": "J",
            })
    write_xml(SCENE / "intersection.con.xml", connections)

    routes = ET.Element("routes")
    ET.SubElement(routes, "vType", id="passenger", vClass="passenger", accel="2.6", decel="4.5",
                  sigma="0.5", length="5", minGap="2.5", maxSpeed=str(network["incoming_speed_limit_m_s"]))
    # One vehicle for every approach × turn, staggered to exercise all 12 links.
    for i, side in enumerate(APPROACHES):
        for j, movement in enumerate(("left", "through", "right")):
            target = network["turn_destination_by_approach"][side][movement]
            vehicle = ET.SubElement(routes, "vehicle", id=f"{side}_{movement}", type="passenger",
                                    depart=str(5 + 5 * (3 * i + j)),
                                    departLane=str(MOVEMENTS.index(movement)), departSpeed="max")
            ET.SubElement(vehicle, "route", edges=f"{side}_in {target}_out")
    write_xml(SCENE / "smoke.rou.xml", routes)

    scenario = ET.Element("configuration")
    inp = ET.SubElement(scenario, "input")
    ET.SubElement(inp, "net-file", value="intersection.net.xml")
    ET.SubElement(inp, "route-files", value="smoke.rou.xml")
    tm = ET.SubElement(scenario, "time")
    ET.SubElement(tm, "begin", value="0")
    ET.SubElement(tm, "end", value="500")
    ET.SubElement(tm, "step-length", value=str(config["simulation"]["step_s"]))
    write_xml(SCENE / "smoke.sumocfg", scenario)

    standalone = ET.Element("configuration")
    inp = ET.SubElement(standalone, "input")
    ET.SubElement(inp, "net-file", value="intersection.net.xml")
    ET.SubElement(inp, "route-files", value="smoke.rou.xml")
    tm = ET.SubElement(standalone, "time")
    ET.SubElement(tm, "begin", value="0")
    ET.SubElement(tm, "end", value="500")
    ET.SubElement(tm, "step-length", value=str(config["simulation"]["step_s"]))
    write_xml(SCENE / "intersection.sumocfg", standalone)


def validate_config(config: dict) -> None:
    n = config["network"]
    s = config["signals"]
    assert n["incoming_lanes_per_approach"] == 3
    assert n["outgoing_lanes_per_approach"] == 2
    assert n["incoming_lane_use_from_left_to_right"] == [["left"], ["through"], ["right"]]
    assert tuple(n["approaches"]) == APPROACHES
    assert len(s["phase_order"]) == len(PHASE_GROUPS) == len(s["fixed_green_s"])
    assert all(s["min_green_s"] <= x <= s["max_green_s"] for x in s["fixed_green_s"])
    assert s["yellow_s"] > 0 and s["all_red_s"] > 0
    assert len(config["state"]["lane_order"]) == 12


def write_signal_program(config: dict, compiled_path: Path) -> None:
    network = ET.parse(compiled_path).getroot()
    links = [c for c in network.findall("connection") if c.get("tl") == "J"]
    link_map = {(c.get("from"), int(c.get("fromLane"))): int(c.get("linkIndex")) for c in links}
    assert len(links) == len(link_map) == 12
    assert sorted(link_map.values()) == list(range(12))
    signal = config["signals"]
    logic = ET.Element("tlLogics")
    tls = ET.SubElement(logic, "tlLogic", id="J", type="static", programID="fixed_stage2", offset="0")
    all_red = "r" * len(links)
    for group_index, members in enumerate(PHASE_GROUPS):
        green = ["r"] * len(links)
        for side, movement in members:
            green[link_map[(f"{side}_in", MOVEMENTS.index(movement))]] = "G"
        green_state = "".join(green)
        base_name = signal["phase_order"][group_index]
        ET.SubElement(tls, "phase", duration=str(signal["fixed_green_s"][group_index]),
                      state=green_state, name=base_name)
        ET.SubElement(tls, "phase", duration=str(signal["yellow_s"]),
                      state=green_state.replace("G", "y"), name=f"{base_name}_yellow")
        ET.SubElement(tls, "phase", duration=str(signal["all_red_s"]),
                      state=all_red, name=f"{base_name}_all_red")
    write_xml(SCENE / "intersection.tll.xml", logic)
    (SCENE / "signal_links.json").write_text(json.dumps({
        f"{side}_{movement}": link_map[(f"{side}_in", MOVEMENTS.index(movement))]
        for side in APPROACHES for movement in MOVEMENTS
    }, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    validate_config(config)
    make_inputs(config)
    netconvert = None
    if len(sys.argv) > 1:
        netconvert = sys.argv[1]
    if not netconvert:
        netconvert = binary("netconvert")
    common = [netconvert, "--node-files", "intersection.nod.xml", "--edge-files", "intersection.edg.xml",
              "--connection-files", "intersection.con.xml", "--no-turnarounds", "true"]
    with tempfile.TemporaryDirectory(prefix="sumo-network-") as temp_dir:
        auto_network = Path(temp_dir) / "intersection.auto.net.xml"
        subprocess.run(common + ["--output-file", str(auto_network)], cwd=SCENE, env=environment(), check=True)
        write_signal_program(config, auto_network)
    subprocess.run(common + ["--tllogic-files", "intersection.tll.xml", "--output-file",
                             "intersection.net.xml"], cwd=SCENE, env=environment(), check=True)
    print(f"Built {SCENE / 'intersection.net.xml'}")


if __name__ == "__main__":
    main()
