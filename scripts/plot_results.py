"""Create publication-style figures from demand, test and validation outputs.

Figures are saved as editable SVG/PDF and 300 dpi PNG under ``results/figures``.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.lines import Line2D
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PHASES = [(0, 900, "low 1"), (900, 1800, "medium 1"), (1800, 2700, "high"),
          (2700, 3600, "medium 2"), (3600, 4500, "low 2")]
STAGE_COLORS = ["#eaf2f8", "#fdf2e9", "#fdebd0", "#fdf2e9", "#eaf2f8"]
LABELS = {"fixed_time": "Fixed-time", "actuated": "Actuated",
          "full_trajectory": "DQN (150 m)", "near_stop_30m": "DQN (30 m)"}


def setup_style():
    plt.rcParams.update({
        "font.family": "DejaVu Serif", "font.size": 10, "axes.titlesize": 12,
        "axes.labelsize": 10, "axes.linewidth": 0.8, "xtick.labelsize": 9,
        "ytick.labelsize": 9, "legend.fontsize": 8.5, "figure.dpi": 150,
        "savefig.dpi": 300, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": "#d9d9d9", "grid.linewidth": 0.55,
        "grid.alpha": 0.7, "lines.linewidth": 1.7,
    })


def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def save_figure(fig, output: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=300, bbox_inches="tight")
    fig.savefig(output.with_suffix(".svg"), bbox_inches="tight")
    fig.savefig(output.with_suffix(".pdf"), bbox_inches="tight")
    plt.close(fig)


def stage_background(ax, *, labels=True):
    for index, (start, end, label) in enumerate(PHASES):
        ax.axvspan(start, end, color=STAGE_COLORS[index], alpha=0.38, zorder=0)
        if labels:
            ax.text((start + end) / 2, 1.015, label, transform=ax.get_xaxis_transform(),
                    ha="center", va="bottom", fontsize=8, color="#555555")
    for boundary in (900, 1800, 2700, 3600):
        ax.axvline(boundary, color="#888888", linestyle=(0, (3, 3)), linewidth=0.8, zorder=1)


def smooth_demand_by_stage(time: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Five-minute weighted smoothing without blending adjacent demand stages."""
    result = np.empty_like(values, dtype=float)
    weights = np.array([1, 2, 3, 2, 1], dtype=float) / 9
    for start, end, _ in PHASES:
        indices = np.flatnonzero((time >= start) & (time < end))
        if not len(indices):
            continue
        segment = values[indices]
        padded = np.pad(segment, (2, 2), mode="edge")
        result[indices] = np.convolve(padded, weights, mode="valid")
    return result


def demand_plot(seed: int, demand_root: Path, test_root: Path, output: Path):
    rows = read_csv(demand_root / f"seed_{seed:04d}" / "demand_curve.csv")
    time = np.array([float(row["minute_start_s"]) for row in rows])
    planned = np.array([float(row["planned_total_flow_veh_h"]) for row in rows])
    realized = np.array([float(row["actual_total_flow_veh_h"]) for row in rows])
    trips = read_csv(test_root / f"seed_{seed:04d}" / "fixed_time" / "trips.csv")
    departed = np.array([float(row["depart_s"]) for row in trips if float(row["depart_s"]) >= 0])
    inserted = np.histogram(departed, bins=np.append(time, time[-1] + 60))[0] * 60.0
    # Only inserted flow shows its raw minute values; all prominent curves are
    # smoothed separately within each stage so transitions remain truthful.
    fig, ax = plt.subplots(figsize=(9.2, 4.95), facecolor="white")
    ax.set_facecolor("white")
    palette = (("Planned flow", planned, "#078b98", "-"),
               ("Generated demand", realized, "#ff764c", "-"),
               ("SUMO inserted", inserted, "#d81b80", (0, (5, 2.5))))
    for boundary in (900, 1800, 2700, 3600):
        ax.axvline(boundary, color="#bcc3ca", linestyle=(0, (3, 4)),
                   linewidth=0.9, zorder=1)
    for label, values, color, linestyle in palette:
        trend = smooth_demand_by_stage(time, values)
        for index, (start, end, _) in enumerate(PHASES):
            mask = (time >= start) & (time < end)
            if label == "SUMO inserted":
                ax.plot(time[mask], values[mask], color=color, linewidth=1.15,
                        alpha=0.28, zorder=2)
            ax.plot(time[mask], trend[mask], color=color, linewidth=2.4,
                    linestyle=linestyle, solid_capstyle="round", dash_capstyle="round",
                    label=label if index == 0 else None, zorder=3)
    for start, end, name in PHASES:
        ax.text((start + end) / 2, 1.015, name, transform=ax.get_xaxis_transform(),
                ha="center", va="bottom", fontsize=8, color="#68737d")
    ax.set(xlim=(0, 4500), xlabel="Simulation time (s)", ylabel="Flow (veh/h)")
    ax.set_xticks([0, 900, 1800, 2700, 3600, 4500])
    ax.set_ylim(bottom=0)
    ax.set_axisbelow(True)
    ax.grid(True, color="#e4e8ec", linewidth=0.7)
    ax.spines["left"].set_color("#64707b")
    ax.spines["bottom"].set_color("#64707b")
    ax.tick_params(colors="#49545e", length=4, width=0.75)
    ax.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.19),
              handlelength=2.8, columnspacing=2.0)
    ax.text(0.0, -0.16, f"Seed {seed}  ·  Faint magenta: inserted vehicles per minute  ·  Bold: 5-minute weighted trend",
            transform=ax.transAxes, ha="left", va="top", fontsize=7.5, color="#7b858f")
    fig.subplots_adjust(left=0.105, right=0.985, top=0.90, bottom=0.27)
    save_figure(fig, output / f"fig1_demand_seed_{seed:04d}")


def stage_flow_by_seed(test_csv: Path, demand_root: Path) -> tuple[list[int], np.ndarray, np.ndarray, np.ndarray]:
    """Return seed × stage mean flows; each stage has fifteen one-minute rows."""
    seeds = sorted({int(row["demand_seed"]) for row in read_csv(test_csv)})
    if not seeds:
        raise ValueError(f"No test seeds in {test_csv}")
    planned = np.empty((len(seeds), len(PHASES)), dtype=float)
    generated = np.empty_like(planned)
    configured = np.empty(len(PHASES), dtype=float)
    for stage_index, (start, end, stage_name) in enumerate(PHASES):
        configured[stage_index] = np.nan
        for seed_index, seed in enumerate(seeds):
            path = demand_root / f"seed_{seed:04d}" / "demand_curve.csv"
            rows = [row for row in read_csv(path)
                    if start <= float(row["minute_start_s"]) < end]
            expected_count = (end - start) // 60
            if len(rows) != expected_count or any(row["stage"] != stage_name.replace(" ", "_") for row in rows):
                raise ValueError(f"Expected {expected_count} minutes for {stage_name}, seed {seed}: {path}")
            base = {float(row["base_total_flow_veh_h"]) for row in rows}
            if len(base) != 1:
                raise ValueError(f"Configured stage flow varies within {path}: {stage_name}")
            stage_base = base.pop()
            if np.isnan(configured[stage_index]):
                configured[stage_index] = stage_base
            elif configured[stage_index] != stage_base:
                raise ValueError(f"Configured flow differs across test seeds: {stage_name}")
            planned[seed_index, stage_index] = np.mean(
                [float(row["planned_total_flow_veh_h"]) for row in rows])
            generated[seed_index, stage_index] = np.mean(
                [float(row["actual_total_flow_veh_h"]) for row in rows])
    return seeds, configured, planned, generated


def test_counts(test_csv: Path, demand_root: Path, output: Path):
    seeds, configured, planned, generated = stage_flow_by_seed(test_csv, demand_root)
    stages = [name for _, _, name in PHASES]
    positions = np.arange(len(stages), dtype=float)
    planned_pct = 100 * (planned / configured[None, :] - 1)
    generated_pct = 100 * (generated / configured[None, :] - 1)
    fig, ax = plt.subplots(figsize=(9.2, 4.8), facecolor="white")
    for axes in (ax,):
        axes.set_facecolor("white")
        axes.spines["top"].set_visible(False)
        axes.spines["right"].set_visible(False)
        axes.spines["left"].set_color("#64707b")
        axes.spines["bottom"].set_color("#64707b")
        axes.tick_params(colors="#49545e", length=4, width=0.75)

    # Relative deviation makes seed variation visible across the 600–1500
    # veh/h stage baselines without changing the underlying observations.
    for offset, values, color in ((-0.19, planned_pct, "#078b98"),
                                  (0.19, generated_pct, "#ff764c")):
        box = ax.boxplot([values[:, index] for index in range(len(stages))],
                         positions=positions + offset, widths=0.32,
                         patch_artist=True, showfliers=False, manage_ticks=False,
                         medianprops={"color": "white", "linewidth": 1.8},
                         whiskerprops={"color": color, "linewidth": 1.1},
                         capprops={"color": color, "linewidth": 1.1})
        for patch in box["boxes"]:
            patch.set(facecolor=color, edgecolor=color, alpha=0.80, linewidth=1.0)
        for index in range(len(stages)):
            jitter = np.linspace(-0.06, 0.06, len(seeds))
            ax.scatter(np.full(len(seeds), positions[index] + offset) + jitter,
                       values[:, index], s=11, color=color, alpha=0.38,
                       linewidths=0, zorder=4)
    ax.axhline(0, color="#d81b80", linewidth=1.7, zorder=2)
    ax.set_xticks(positions, [f"{name}\n{base:g} veh/h" for name, base in zip(stages, configured)])
    ax.set_ylabel("Deviation from configured stage flow (%)")
    ax.set_title("Seed variation in five-stage demand", pad=12)
    ax.grid(axis="y", color="#e4e8ec", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.legend(handles=[
        Line2D([], [], color="#078b98", linewidth=5, label="Planned"),
        Line2D([], [], color="#ff764c", linewidth=5, label="Generated"),
        Line2D([], [], color="#d81b80", linewidth=1.7, label="Configured (0%)")],
        frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.16))
    fig.subplots_adjust(left=0.11, right=0.985, top=0.90, bottom=0.24)
    save_figure(fig, output / "fig2_seed_stage_flow_boxplot")

    deviation = generated - configured[None, :]
    extent = max(1.0, float(np.max(np.abs(deviation))))
    cmap = LinearSegmentedColormap.from_list("seed_flow", ["#f4a8cf", "#ffffff", "#91d4d9"])
    fig, heat = plt.subplots(figsize=(9.2, 5.7), facecolor="white")
    heat.set_facecolor("white")
    image = heat.imshow(deviation, aspect="auto", interpolation="nearest", cmap=cmap,
                        norm=TwoSlopeNorm(vmin=-extent, vcenter=0, vmax=extent))
    heat.set_xticks(positions, stages)
    heat.set_yticks(np.arange(len(seeds)), [str(seed) for seed in seeds], fontsize=7.5)
    heat.set_xticks(np.arange(-0.5, len(stages), 1), minor=True)
    heat.set_yticks(np.arange(-0.5, len(seeds), 1), minor=True)
    heat.grid(which="minor", color="white", linewidth=1.2)
    heat.tick_params(which="minor", bottom=False, left=False)
    heat.set_xlabel("Demand stage")
    heat.set_ylabel("Test seed")
    heat.set_title("Seed-wise generated flow deviation", pad=12)
    heat.tick_params(length=0)
    heat.spines[:].set_visible(False)
    colorbar = fig.colorbar(image, ax=heat, location="right", fraction=0.035, pad=0.025)
    colorbar.set_label("Generated minus configured (veh/h)", fontsize=9)
    colorbar.outline.set_visible(False)
    colorbar.ax.tick_params(labelsize=8, colors="#49545e")
    fig.subplots_adjust(left=0.11, right=0.95, top=0.91, bottom=0.12)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "fig2_seed_stage_flow.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["seed", "stage", "configured_flow_veh_h", "planned_stage_mean_flow_veh_h",
                         "generated_stage_mean_flow_veh_h", "generated_minus_configured_veh_h"])
        for seed_index, seed in enumerate(seeds):
            for stage_index, stage in enumerate(stages):
                writer.writerow([seed, stage, configured[stage_index], planned[seed_index, stage_index],
                                 generated[seed_index, stage_index], deviation[seed_index, stage_index]])
    save_figure(fig, output / "fig2_seed_stage_flow_heatmap")


def load_queue_series(test_root: Path, seeds: list[int], controller: str):
    series = []
    for seed in seeds:
        path = test_root / f"seed_{seed:04d}" / controller / "intervals.csv"
        rows = read_csv(path)
        by_time = {int(float(row["time_s"])): float(row["queue_count"]) for row in rows}
        series.append(by_time)
    times = np.arange(1, 4501)
    matrix = np.array([[row.get(int(time), np.nan) for time in times] for row in series], dtype=float)
    if np.isnan(matrix).any():
        raise ValueError(f"Missing queue observations in 1–4500 s for {controller}")
    # Smooth each seed first, then measure between-seed spread around the same
    # trend shown by the solid line. This is variability, not a confidence interval.
    kernel = np.ones(61, dtype=float) / 61
    smoothed = np.array([
        np.convolve(np.pad(row, (30, 30), mode="edge"), kernel, mode="valid")
        for row in matrix
    ])
    spread = (smoothed.std(axis=0, ddof=1) if len(seeds) > 1
              else np.zeros(len(times)))
    return times, smoothed.mean(axis=0), spread


def queue_plot(test_root: Path, seeds: list[int], output: Path):
    fig, ax = plt.subplots(figsize=(9.2, 4.95), facecolor="white")
    ax.set_facecolor("white")
    palette = (("fixed_time", "#20a6ac"),
               ("actuated", "#ff764c"),
               ("full_trajectory", "#d81b80"))
    for boundary in (900, 1800, 2700, 3600):
        ax.axvline(boundary, color="#bcc3ca", linestyle=(0, (3, 4)),
                   linewidth=0.9, zorder=1)
    for controller, color in palette:
        times, trend, spread = load_queue_series(test_root, seeds, controller)
        ax.fill_between(times, np.maximum(0, trend - spread), trend + spread,
                        color=color, alpha=0.15, linewidth=0, zorder=2)
        ax.plot(times, trend, color=color, linewidth=2.4, solid_capstyle="round",
                label=LABELS[controller], zorder=3)
    for start, end, name in PHASES:
        ax.text((start + end) / 2, 1.015, name, transform=ax.get_xaxis_transform(),
                ha="center", va="bottom", fontsize=8, color="#68737d")
    ax.set(xlim=(0, 4500), xlabel="Simulation time (s)",
           ylabel="Mean queue (vehicles)")
    ax.set_xticks([0, 900, 1800, 2700, 3600, 4500])
    ax.set_ylim(bottom=0)
    ax.set_axisbelow(True)
    ax.grid(True, color="#e4e8ec", linewidth=0.7)
    ax.spines["left"].set_color("#64707b")
    ax.spines["bottom"].set_color("#64707b")
    ax.tick_params(colors="#49545e", length=4, width=0.75)
    ax.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.19),
              handlelength=2.8, columnspacing=2.0)
    ax.text(0.0, -0.16, f"{len(seeds)} test seeds  ·  Solid: 61-second mean  ·  Shading: ±1 SD across seeds",
            transform=ax.transAxes, ha="left", va="top", fontsize=7.5, color="#7b858f")
    fig.subplots_adjust(left=0.105, right=0.985, top=0.90, bottom=0.27)
    save_figure(fig, output / "fig3_queue_time_series")


def stage_time_loss(test_root: Path, seeds: list[int], output: Path):
    controllers = ("fixed_time", "actuated", "full_trajectory")
    palette = {"fixed_time": "#20a6ac", "actuated": "#ff764c",
               "full_trajectory": "#d81b80"}
    records = []
    for seed in seeds:
        for controller in controllers:
            path = test_root / f"seed_{seed:04d}" / controller / "trips.csv"
            trips = read_csv(path)
            for start, end, name in PHASES:
                values = [float(item["time_loss_s"]) for item in trips
                          if start <= float(item["planned_depart_s"]) < end and float(item["arrival_s"]) >= 0]
                if not values:
                    raise ValueError(f"No completed vehicles for {name}, {controller}, seed {seed}")
                records.append({"stage": name, "stage_start_s": start, "stage_end_s": end,
                                "controller": controller, "seed": seed,
                                "seed_mean_time_loss_s": float(np.mean(values))})
    summary = []
    for start, end, name in PHASES:
        for controller in controllers:
            values = [row["seed_mean_time_loss_s"] for row in records
                      if row["stage"] == name and row["controller"] == controller]
            summary.append({"stage": name, "stage_start_s": start, "stage_end_s": end,
                            "controller": controller, "mean_time_loss_s": float(np.mean(values)),
                            "seed_count": len(values)})
    output.mkdir(parents=True, exist_ok=True)
    with (output / "stage_time_loss_mean.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["stage", "stage_start_s", "stage_end_s", "controller",
                  "mean_time_loss_s", "seed_count"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(summary)
    fig, ax = plt.subplots(figsize=(9.2, 4.95), facecolor="white")
    ax.set_facecolor("white")
    stages = [item[2] for item in PHASES]
    x = np.arange(len(stages), dtype=float)
    width = 0.23
    for index, controller in enumerate(controllers):
        means = [next(row["mean_time_loss_s"] for row in summary
                      if row["stage"] == stage and row["controller"] == controller)
                 for stage in stages]
        ax.bar(x + (index - 1) * width, means, width=width,
               color=palette[controller], alpha=0.88, edgecolor="none",
               label=LABELS[controller], zorder=3)
    ax.set(xlim=(-0.58, 4.58), xlabel="Demand stage",
           ylabel="Mean timeLoss (s/vehicle)")
    ax.set_xticks(x, stages)
    ax.set_ylim(bottom=0)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#e4e8ec", linewidth=0.7)
    ax.spines["left"].set_color("#64707b")
    ax.spines["bottom"].set_color("#64707b")
    ax.tick_params(colors="#49545e", length=4, width=0.75)
    ax.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.19),
              handlelength=2.8, columnspacing=2.0)
    ax.text(0.0, -0.16, f"{len(seeds)} test seeds  ·  Bars: mean of seed-wise stage averages",
            transform=ax.transAxes, ha="left", va="top", fontsize=7.5, color="#7b858f")
    fig.subplots_adjust(left=0.105, right=0.985, top=0.95, bottom=0.27)
    save_figure(fig, output / "fig4_stage_time_loss")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-root", type=Path, default=ROOT / "results" / "test" / "model_seed_0_comparison")
    parser.add_argument("--demand-root", type=Path, default=ROOT / "results" / "demand")
    parser.add_argument("--demand-seed", type=int, default=27)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results" / "figures")
    parser.add_argument("--only", choices=("all", "fig1", "fig2", "fig3", "fig4"), default="all")
    args = parser.parse_args()
    setup_style()
    test_rows = read_csv(args.test_root / "test_results.csv")
    seeds = sorted({int(row["demand_seed"]) for row in test_rows})
    if not seeds:
        parser.error("test_results.csv contains no rows")
    if args.only in ("all", "fig1"):
        demand_plot(args.demand_seed, args.demand_root, args.test_root, args.output_dir)
    if args.only in ("all", "fig2"):
        test_counts(args.test_root / "test_results.csv", args.demand_root, args.output_dir)
    if args.only in ("all", "fig3"):
        queue_plot(args.test_root, seeds, args.output_dir)
    if args.only in ("all", "fig4"):
        stage_time_loss(args.test_root, seeds, args.output_dir)
    print(json.dumps({"status": "PASS", "output_dir": str(args.output_dir),
                      "test_seed_count": len(seeds), "selection": args.only}, indent=2))


if __name__ == "__main__":
    main()
