"""Capture the real SUMO GUI intersection and compose a paper-ready figure.

Run this on Ubuntu under xvfb-run when the server has no desktop display.
The screenshot uses the network's fixed-time program only to show vehicles;
it is an infrastructure illustration, not an RL evaluation result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from sumo_runtime import binary, load_traci, environment


ROOT = Path(__file__).resolve().parents[1]
VIEW = "View #0"
PHASES = ("EW through + right", "EW left", "NS through + right", "NS left")
COLORS = ("#158e98", "#f17655", "#cf287c", "#4c6675")


def capture(config: Path, screenshot: Path, target_time: int, width: int) -> dict:
    traci = load_traci()
    os.environ.update(environment())
    screenshot.parent.mkdir(parents=True, exist_ok=True)
    gui_log = screenshot.parent / "intersection_sumo_gui.log"
    command = [binary("sumo-gui"), "-c", str(config.resolve()),
               "--no-step-log", "true", "--start", "true",
               "--window-size", "1100,1100", "--seed", "2000",
               "--log", str(gui_log.resolve())]
    os.environ.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
    started = False
    try:
        print(f"Starting SUMO GUI: {' '.join(command)}", flush=True)
        # TraCI retries only cover opening the socket; getVersion() can also
        # hang after the socket opens if the GUI event loop stops responding.
        def on_startup_timeout(_signum, _frame):
            raise TimeoutError(f"SUMO GUI did not answer the TraCI handshake within 30 s. "
                               f"Check {gui_log} and the GUI output above.")

        previous_handler = signal.signal(signal.SIGALRM, on_startup_timeout)
        signal.alarm(30)
        try:
            traci.start(command, numRetries=10, verbose=True, stdout=sys.stdout)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous_handler)
        started = True
        if not traci.gui.hasView(VIEW):
            raise RuntimeError(f"SUMO GUI view {VIEW!r} is unavailable")
        # The compiled network uses the converted 0..400 m coordinate system;
        # J is at (200, 200). Show approximately 150 m of each arm.
        traci.gui.setSchema(VIEW, "real world")
        traci.gui.setBoundary(VIEW, 43, 43, 357, 357)
        traci.gui.setAngle(VIEW, 0)
        while traci.simulation.getTime() < target_time:
            traci.simulationStep()
            current_time = int(traci.simulation.getTime())
            if current_time > 0 and current_time % 300 == 0:
                print(f"Simulation reached {current_time}/{target_time} s", flush=True)
        phase_index = int(traci.trafficlight.getPhase("J"))
        vehicle_count = len(traci.vehicle.getIDList())
        traci.gui.screenshot(VIEW, str(screenshot.resolve()), width, width)
        traci.simulationStep()  # TraCI writes the screenshot on the next step.
        if not screenshot.is_file() or screenshot.stat().st_size < 10000:
            raise RuntimeError(f"SUMO GUI did not produce a usable screenshot: {screenshot}")
        return {"requested_time_s": target_time,
                "captured_after_step_s": int(traci.simulation.getTime()),
                "phase_index_before_capture": phase_index,
                "green_group_before_capture": PHASES[phase_index // 3],
                "vehicle_count_before_capture": vehicle_count,
                "gui_scheme": "real world",
                "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest()}
    finally:
        if started:
            traci.close()


def compose(screenshot: Path, output: Path, metadata: dict) -> None:
    image = plt.imread(screenshot)
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42,
                         "svg.fonttype": "none"})
    fig = plt.figure(figsize=(12.6, 8.2), facecolor="#f9fbfb")
    scene = fig.add_axes((0.035, 0.075, 0.62, 0.85))
    scene.imshow(image)
    scene.set_aspect("equal", adjustable="box")
    scene.set_xticks([])
    scene.set_yticks([])
    for spine in scene.spines.values():
        spine.set(color="#d3dfe1", linewidth=1.2)

    info = fig.add_axes((0.69, 0.075, 0.285, 0.85))
    info.set_xlim(0, 1)
    info.set_ylim(0, 1)
    info.axis("off")
    info.text(0, 0.98, "FOUR-APPROACH", color="#158e98", fontsize=10,
              weight="bold", va="top", transform=info.transAxes)
    info.text(0, 0.92, "Signalized\nintersection", color="#233c45",
              fontsize=23, weight="bold", va="top", linespacing=1.1,
              transform=info.transAxes)
    info.plot([0, 1], [0.748, 0.748], color="#c9d8db", linewidth=1.1)

    facts = (("04", "approaches"), ("12", "incoming lanes"),
             ("150 m", "upstream observation"), ("04", "green phase groups"))
    for row, (number, label) in enumerate(facts):
        top = 0.70 - row * 0.13
        box = FancyBboxPatch((0, top - 0.095), 1.0, 0.105,
                             boxstyle="round,pad=0.008,rounding_size=0.018",
                             facecolor="#edf4f4", edgecolor="none")
        info.add_patch(box)
        info.text(0.06, top - 0.043, number, fontsize=17, weight="bold",
                  color="#158e98", va="center")
        info.text(0.38, top - 0.043, label, fontsize=10.2,
                  color="#415761", va="center")

    info.text(0, 0.155, "LEFT  /  THROUGH  /  RIGHT", fontsize=9,
              weight="bold", color="#415761", va="center")
    info.text(0, 0.113, "Dedicated inbound lanes on each arm",
              fontsize=9.5, color="#62747c", va="center")
    info.text(0, 0.044,
              f"SUMO GUI  ·  fixed-time scene  ·  t ≈ {metadata['captured_after_step_s']} s",
              fontsize=8.2, color="#74868e", va="center")

    output.parent.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "pdf", "svg"):
        fig.savefig(output.with_suffix(f".{extension}"), dpi=300,
                    facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sumocfg", type=Path,
                        default=ROOT / "results" / "demand" / "seed_2000" / "demand.sumocfg")
    parser.add_argument("--snapshot-time", type=int, default=1950)
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "results" / "figures")
    parser.add_argument("--screenshot-px", type=int, default=2400)
    args = parser.parse_args()
    if not args.sumocfg.is_file():
        parser.error(f"SUMO config not found: {args.sumocfg}; generate demand seed 2000 first")
    network_setting = ET.parse(args.sumocfg).getroot().find("./input/net-file")
    if network_setting is None or not (args.sumocfg.parent / network_setting.get("value", "")).resolve().is_file():
        parser.error(f"SUMO config has an invalid network path: {args.sumocfg}; regenerate the demand config")
    if args.snapshot_time < 0 or args.screenshot_px < 1000:
        parser.error("snapshot time must be nonnegative and screenshot width at least 1000 px")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    screenshot = args.output_dir / "intersection_sumo_gui_raw.png"
    output = args.output_dir / "fig8_sumo_intersection_seed_2000"
    details = capture(args.sumocfg, screenshot, args.snapshot_time, args.screenshot_px)
    compose(screenshot, output, details)
    (args.output_dir / "fig8_sumo_intersection_metadata.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "PASS", "screenshot": str(screenshot),
                      "figure": str(output), **details}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
