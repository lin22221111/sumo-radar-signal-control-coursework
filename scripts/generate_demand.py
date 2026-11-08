"""Generate reproducible, time-varying traffic demand for the SUMO junction.

The generator follows ``config/experiment.json``:

* five 900 s demand stages;
* one demand update every 60 s;
* approach split E/W/N/S and stage-specific turn shares;
* independent +/-15% minute flow variation;
* independent +/-3 percentage-point turn-share jitter, renormalized;
* Poisson vehicle arrivals within each minute.

Outputs are written to a seed-specific directory and include a SUMO route file,
long-form minute demand CSV, aggregate summary JSON, metadata and an SVG curve.
Only the Python standard library is required.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "experiment.json"
APPROACHES = ("E", "W", "N", "S")
MOVEMENTS = ("left", "through", "right")
LANE_BY_MOVEMENT = {"right": 0, "through": 1, "left": 2}


def poisson(rng: random.Random, mean: float) -> int:
    """Draw a Poisson variate without a third-party dependency."""
    if mean <= 0:
        return 0
    # Knuth's method is exact and adequate for the minute means here (< 20).
    limit = math.exp(-mean)
    product = 1.0
    count = 0
    while product > limit:
        count += 1
        product *= rng.random()
    return count - 1


def clamp_normalized_shares(
    rng: random.Random, base: dict[str, float], jitter: float
) -> dict[str, float]:
    values = {movement: max(0.0, base[movement] + rng.uniform(-jitter, jitter))
              for movement in MOVEMENTS}
    total = sum(values.values())
    if total <= 0:
        return {movement: 1.0 / len(MOVEMENTS) for movement in MOVEMENTS}
    return {movement: values[movement] / total for movement in MOVEMENTS}


def stage_for_time(stages: list[dict], time_s: int) -> dict:
    for stage in stages:
        if stage["start_s"] <= time_s < stage["end_s"]:
            return stage
    raise ValueError(f"No demand stage covers t={time_s}")


def write_routes(path: Path, vehicles: list[dict], config: dict) -> None:
    network = config["network"]
    routes = ET.Element("routes")
    ET.SubElement(
        routes, "vType", id="passenger", vClass="passenger", accel="2.6",
        decel="4.5", sigma="0.5", length="5", minGap="2.5",
        maxSpeed=str(network["incoming_speed_limit_m_s"]),
    )
    destinations = network["turn_destination_by_approach"]
    for vehicle in vehicles:
        element = ET.SubElement(
            routes, "vehicle", id=vehicle["id"], type="passenger",
            depart=f"{vehicle['depart_s']:.3f}",
            departLane=str(LANE_BY_MOVEMENT[vehicle["movement"]]),
            departSpeed="max",
        )
        target = destinations[vehicle["approach"]][vehicle["movement"]]
        ET.SubElement(element, "route", edges=f"{vehicle['approach']}_in {target}_out")
    ET.indent(routes, space="  ")
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + ET.tostring(routes, encoding="unicode") + "\n",
        encoding="utf-8",
    )


def write_sumocfg(path: Path, config: dict) -> None:
    configuration = ET.Element("configuration")
    input_element = ET.SubElement(configuration, "input")
    network_path = ROOT / "scenario" / "intersection.net.xml"
    relative_network = os.path.relpath(network_path, path.parent).replace("\\", "/")
    ET.SubElement(input_element, "net-file", value=relative_network)
    ET.SubElement(input_element, "route-files", value="demand.rou.xml")
    time_element = ET.SubElement(configuration, "time")
    ET.SubElement(time_element, "begin", value="0")
    ET.SubElement(time_element, "end", value=str(int(config["simulation"]["demand_end_s"] + config["simulation"]["clearance_max_s"])))
    ET.SubElement(time_element, "step-length", value=str(config["simulation"]["step_s"]))
    ET.indent(configuration, space="  ")
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + ET.tostring(configuration, encoding="unicode") + "\n",
        encoding="utf-8",
    )


def write_curve(path: Path, rows: list[dict], stages: list[dict]) -> None:
    """Write a dependency-free SVG showing planned and realized total flow."""
    width, height = 1100, 500
    left, right, top, bottom = 70, 30, 35, 60
    plot_w, plot_h = width - left - right, height - top - bottom
    max_flow = max(1.0, max(float(row["base_total_flow_veh_h"]) for row in rows) * 1.25)

    def point(index: int, value: float) -> tuple[float, float]:
        x = left + plot_w * index / max(1, len(rows) - 1)
        y = top + plot_h * (1 - value / max_flow)
        return x, y

    planned = " ".join(f"{x:.1f},{y:.1f}" for x, y in
                       (point(i, float(row["planned_total_flow_veh_h"]))
                        for i, row in enumerate(rows)))
    actual = " ".join(f"{x:.1f},{y:.1f}" for x, y in
                      (point(i, float(row["actual_total_flow_veh_h"]))
                       for i, row in enumerate(rows)))
    grid = []
    for value in (0, 500, 1000, 1500, 2000):
        if value > max_flow:
            continue
        y = point(0, value)[1]
        grid.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" stroke="#e5e7eb"/>')
        grid.append(f'<text x="{left-8}" y="{y+4:.1f}" text-anchor="end" font-size="12">{value}</text>')
    boundaries = []
    for stage in stages:
        index = int(stage["start_s"]) // 60
        x = point(min(index, len(rows) - 1), 0)[0]
        boundaries.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top+plot_h}" stroke="#9ca3af" stroke-dasharray="4 4"/>')
        boundaries.append(f'<text x="{x+4:.1f}" y="{top+16}" font-size="12">{stage["name"]}</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <rect width="100%" height="100%" fill="white"/>
  <text x="{left}" y="20" font-size="16" font-weight="bold">Minute demand (seed-specific)</text>
  {''.join(grid)}
  {''.join(boundaries)}
  <polyline points="{planned}" fill="none" stroke="#2563eb" stroke-width="2"/>
  <polyline points="{actual}" fill="none" stroke="#dc2626" stroke-width="1.5"/>
  <line x1="{left}" y1="{top+plot_h}" x2="{width-right}" y2="{top+plot_h}" stroke="#111827"/>
  <line x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}" stroke="#111827"/>
  <text x="{width/2}" y="{height-12}" text-anchor="middle" font-size="13">simulation time (s)</text>
  <text x="16" y="{height/2}" transform="rotate(-90 16 {height/2})" text-anchor="middle" font-size="13">flow (veh/h)</text>
  <line x1="{width-250}" y1="25" x2="{width-220}" y2="25" stroke="#2563eb" stroke-width="2"/><text x="{width-214}" y="29" font-size="12">planned</text>
  <line x1="{width-140}" y1="25" x2="{width-110}" y2="25" stroke="#dc2626" stroke-width="1.5"/><text x="{width-104}" y="29" font-size="12">realized</text>
</svg>\n'''
    path.write_text(svg, encoding="utf-8")


def generate(config: dict, seed: int, output_dir: Path) -> dict:
    demand = config["demand"]
    stages = demand["stages"]
    interval = int(demand["update_interval_s"])
    fluctuation = demand["flow_fluctuation_uniform"]
    turn_jitter = float(demand["turn_share_jitter_absolute"])
    rng = random.Random(seed)
    rows: list[dict] = []
    vehicles: list[dict] = []
    counts = Counter()
    stage_counts = Counter()
    minute_totals: dict[int, int] = defaultdict(int)
    vehicle_number = 0

    for minute_start in range(0, int(config["simulation"]["demand_end_s"]), interval):
        stage = stage_for_time(stages, minute_start)
        base_total = float(stage["total_flow_veh_h"])
        planned_total = 0.0
        actual_total = 0
        for approach in APPROACHES:
            approach_share = float(demand["approach_share"][approach])
            flow_multiplier = 1.0 + rng.uniform(float(fluctuation[0]), float(fluctuation[1]))
            planned_approach = base_total * approach_share * flow_multiplier
            shares = clamp_normalized_shares(rng, stage["turn_share"], turn_jitter)
            for movement in MOVEMENTS:
                planned = planned_approach * shares[movement]
                count = poisson(rng, planned * interval / 3600.0)
                planned_total += planned
                actual_total += count
                counts[(approach, movement)] += count
                stage_counts[(stage["name"], approach, movement)] += count
                for _ in range(count):
                    depart = minute_start + rng.random() * interval
                    vehicle_number += 1
                    vehicles.append({
                        "id": f"v_{seed}_{vehicle_number:07d}",
                        "depart_s": depart,
                        "approach": approach,
                        "movement": movement,
                        "stage": stage["name"],
                    })
            row = {
                "minute_start_s": minute_start,
                "stage": stage["name"],
                "approach": approach,
                "base_total_flow_veh_h": base_total,
                "approach_share": approach_share,
                "flow_multiplier": flow_multiplier,
                "planned_approach_flow_veh_h": planned_approach,
                "actual_approach_count": sum(1 for vehicle in vehicles
                                              if vehicle["stage"] == stage["name"]
                                              and minute_start <= vehicle["depart_s"] < minute_start + interval
                                              and vehicle["approach"] == approach),
            }
            for movement in MOVEMENTS:
                row[f"turn_share_{movement}"] = shares[movement]
                row[f"planned_{movement}_flow_veh_h"] = planned_approach * shares[movement]
                row[f"actual_{movement}_count"] = sum(1 for vehicle in vehicles
                                                       if vehicle["stage"] == stage["name"]
                                                       and minute_start <= vehicle["depart_s"] < minute_start + interval
                                                       and vehicle["approach"] == approach
                                                       and vehicle["movement"] == movement)
            rows.append(row)
        minute_totals[minute_start] = actual_total

    vehicles.sort(key=lambda item: (item["depart_s"], item["id"]))
    output_dir.mkdir(parents=True, exist_ok=True)
    route_path = output_dir / "demand.rou.xml"
    write_routes(route_path, vehicles, config)
    sumocfg_path = output_dir / "demand.sumocfg"
    write_sumocfg(sumocfg_path, config)

    # Collapse the long-form rows to one row per minute for the demand curve.
    curve_rows = []
    for minute_start in range(0, int(config["simulation"]["demand_end_s"]), interval):
        stage = stage_for_time(stages, minute_start)
        minute_rows = [r for r in rows if r["minute_start_s"] == minute_start]
        curve_rows.append({
            "minute_start_s": minute_start,
            "stage": stage["name"],
            "base_total_flow_veh_h": stage["total_flow_veh_h"],
            "planned_total_flow_veh_h": sum(r["planned_approach_flow_veh_h"] for r in minute_rows),
            "actual_total_flow_veh_h": minute_totals[minute_start] * 3600 / interval,
        })

    csv_path = output_dir / "demand_minute.csv"
    fieldnames = list(rows[0].keys()) if rows else []
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    curve_csv_path = output_dir / "demand_curve.csv"
    with curve_csv_path.open("w", newline="", encoding="utf-8") as handle:
        curve_fields = ["minute_start_s", "stage", "base_total_flow_veh_h",
                        "planned_total_flow_veh_h", "actual_total_flow_veh_h"]
        writer = csv.DictWriter(handle, fieldnames=curve_fields)
        writer.writeheader()
        writer.writerows(curve_rows)

    curve_path = output_dir / "demand_curve.svg"
    write_curve(curve_path, curve_rows, stages)

    total_expected = sum(float(s["total_flow_veh_h"]) * (s["end_s"] - s["start_s"]) / 3600 for s in stages)
    total_actual = len(vehicles)
    turn_totals = {movement: sum(counts[(approach, movement)] for approach in APPROACHES)
                   for movement in MOVEMENTS}
    actual_turn_shares = {movement: count / total_actual if total_actual else 0.0
                          for movement, count in turn_totals.items()}
    stage_actual = {}
    for stage in stages:
        stage_name = stage["name"]
        stage_total = sum(stage_counts[(stage_name, approach, movement)]
                          for approach in APPROACHES for movement in MOVEMENTS)
        stage_actual[stage_name] = {
            "configured_flow_veh_h": stage["total_flow_veh_h"],
            "actual_count": stage_total,
            "actual_flow_veh_h": stage_total * 3600 / (stage["end_s"] - stage["start_s"]),
            "turn_counts": {movement: sum(stage_counts[(stage_name, approach, movement)] for approach in APPROACHES)
                            for movement in MOVEMENTS},
        }
        stage_actual[stage_name]["turn_shares"] = {
            movement: stage_actual[stage_name]["turn_counts"][movement] / stage_total
            if stage_total else 0.0 for movement in MOVEMENTS
        }

    digest = hashlib.sha256(route_path.read_bytes()).hexdigest()
    metadata = {
        "generator": "scripts/generate_demand.py",
        "seed": seed,
        "config_path": str(CONFIG_PATH),
        "update_interval_s": interval,
        "arrival_process": demand["arrival_process"],
        "vehicle_count": total_actual,
        "expected_vehicle_count_without_poisson_noise": total_expected,
        "actual_flow_veh_h": total_actual * 3600 / int(config["simulation"]["demand_end_s"]),
        "actual_approach_counts": {
            approach: sum(counts[(approach, movement)] for movement in MOVEMENTS)
            for approach in APPROACHES
        },
        "actual_turn_counts": turn_totals,
        "actual_turn_shares": actual_turn_shares,
        "stage_summary": stage_actual,
        "route_sha256": digest,
        "files": {
            "routes": route_path.name,
            "sumocfg": sumocfg_path.name,
            "minute_csv": csv_path.name,
            "curve_csv": curve_csv_path.name,
            "curve_svg": curve_path.name,
        },
    }
    # The metadata is intentionally written last so its hash and counts match
    # the finalized route and summary files.
    (output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True, help="demand random seed")
    parser.add_argument("--output-dir", type=Path,
                        help="output directory (default: results/demand/seed_<seed>)")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    output_dir = args.output_dir or ROOT / "results" / "demand" / f"seed_{args.seed:04d}"
    metadata = generate(config, args.seed, output_dir)
    print(json.dumps({
        "seed": args.seed,
        "output_dir": str(output_dir),
        "vehicle_count": metadata["vehicle_count"],
        "actual_flow_veh_h": round(metadata["actual_flow_veh_h"], 3),
        "actual_approach_counts": metadata["actual_approach_counts"],
        "actual_turn_shares": {k: round(v, 4) for k, v in metadata["actual_turn_shares"].items()},
        "route_sha256": metadata["route_sha256"],
    }, indent=2))


if __name__ == "__main__":
    main()
