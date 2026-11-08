"""Plot signal phases and queues around two demand changes for paired policies."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
METHODS = (("actuated", "Actuated", "#ff764c"),
           ("full_trajectory", "DQN (150 m)", "#d81b80"))
WINDOWS = (("rise", "Medium to high", 1800),
           ("fall", "High to medium", 2700))
PHASE_NAMES = ("EW through/right", "EW left", "NS through/right", "NS left")
PHASE_COLORS = ("#20a6ac", "#77bfc4", "#d81b80", "#e68ab6")
YELLOW_COLOR = "#efbb65"
ALL_RED_COLOR = "#b7c0c8"


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {path}; rerun collect_rl_plot_data.py if this is the DQN phase file")
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_series(test_root: Path, seed: int, controller: str) -> tuple[np.ndarray, np.ndarray]:
    folder = test_root / f"seed_{seed:04d}" / controller
    phase_rows = read_csv(folder / "phases.csv")
    queue_rows = read_csv(folder / "intervals.csv")
    phases = {int(float(row["time_s"])): int(row["phase_index"]) for row in phase_rows}
    queues = {int(float(row["time_s"])): float(row["queue_count"]) for row in queue_rows}
    if len(phases) != len(phase_rows) or len(queues) != len(queue_rows):
        raise ValueError(f"Duplicate simulation time in {folder}")
    times = np.arange(1, 3000)
    if any(time not in phases or time not in queues for time in times):
        raise ValueError(f"Incomplete phase or queue series through 2999 s in {folder}")
    phase_values = np.array([phases[int(time)] for time in times], dtype=int)
    queue_values = np.array([queues[int(time)] for time in times], dtype=float)
    if np.any((phase_values < 0) | (phase_values > 11)) or not np.isfinite(queue_values).all():
        raise ValueError(f"Invalid phase or queue values in {folder}")
    return phase_values, queue_values


def phase_color(index: int) -> str:
    mode = index % 3
    if mode == 1:
        return YELLOW_COLOR
    if mode == 2:
        return ALL_RED_COLOR
    return PHASE_COLORS[index // 3]


def phase_segments(indices: np.ndarray, first_time: int) -> list[tuple[int, int, int]]:
    boundaries = np.r_[0, np.flatnonzero(np.diff(indices)) + 1, len(indices)]
    return [(first_time + int(start), int(end - start), int(indices[start]))
            for start, end in zip(boundaries[:-1], boundaries[1:])]


def window_metrics(phases: np.ndarray, queues: np.ndarray, boundary: int) -> dict:
    before = queues[boundary - 300 - 1:boundary - 1]
    after = queues[boundary - 1:boundary + 300 - 1]
    # A green-to-yellow edge marks the start of a legal phase change.
    switch_times = [time for time in range(boundary, boundary + 300)
                    if phases[time - 2] % 3 == 0
                    and phases[time - 1] == phases[time - 2] + 1]
    return {
        "mean_queue_before_veh": float(before.mean()),
        "mean_queue_after_veh": float(after.mean()),
        "max_queue_after_veh": float(after.max()),
        "queue_change_last60_minus_first60_veh": float(after[-60:].mean() - after[:60].mean()),
        "switches_after": len(switch_times),
        "first_switch_after_s": switch_times[0] - boundary if switch_times else None,
    }


def write_table(rows: list[dict], output: Path, seed: int) -> None:
    output.mkdir(parents=True, exist_ok=True)
    fields = ["window", "boundary_s", "controller", "mean_queue_before_veh",
              "mean_queue_after_veh", "max_queue_after_veh",
              "queue_change_last60_minus_first60_veh", "switches_after",
              "first_switch_after_s"]
    with (output / f"signal_response_seed_{seed:04d}.csv").open(
            "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        r"\begin{table}[htbp]", r"\centering\scriptsize",
        r"\setlength{\tabcolsep}{3pt}",
        rf"\caption{{需求转换窗口的相位响应与排队比较（测试种子{seed}）}}",
        rf"\label{{tab:signal-response-{seed}}}",
        r"\begin{tabular}{llrrrrrr}", r"\toprule",
        r"窗口 & 方法 & \shortstack{前300 s\\平均排队/辆} & "
        r"\shortstack{后300 s\\平均排队/辆} & "
        r"\shortstack{后300 s\\最大排队/辆} & "
        r"\shortstack{后段减前段\\平均排队/辆} & "
        r"\shortstack{后300 s\\换相次数} & "
        r"\shortstack{首次换相\\距边界/s} \\",
        r"\midrule",
    ]
    for row in rows:
        label = r"平峰$\to$高峰" if row["window"] == "rise" else r"高峰$\to$平峰"
        method = "感应" if row["controller"] == "actuated" else "DQN 150~m"
        first = (str(row["first_switch_after_s"])
                 if row["first_switch_after_s"] is not None else "--")
        values = [label, method,
                  f"{row['mean_queue_before_veh']:.2f}",
                  f"{row['mean_queue_after_veh']:.2f}",
                  f"{row['max_queue_after_veh']:.0f}",
                  f"{row['queue_change_last60_minus_first60_veh']:+.2f}",
                  str(row["switches_after"]), first]
        lines.append(" & ".join(values) + r" \\")
    lines.extend([
        r"\bottomrule", r"\end{tabular}",
        r"\par\vspace{2pt}\footnotesize 前后窗口分别为边界前、后300~s；"
        r"后段减前段比较边界后最后60~s与最初60~s的平均排队。"
        r"换相次数按绿灯进入黄灯计数；首次换相时距仅为描述性指标，"
        r"不能单独证明控制器及时响应需求。",
        r"\end{table}",
    ])
    (output / f"signal_response_seed_{seed:04d}.tex").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")


def style_axis(ax: plt.Axes) -> None:
    ax.set_facecolor("white")
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#e4e8ec", linewidth=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#64707b")
    ax.spines["bottom"].set_color("#64707b")
    ax.tick_params(colors="#49545e", length=4, width=0.75)


def plot(loaded: dict[str, tuple[np.ndarray, np.ndarray]], output: Path, seed: int) -> None:
    fig = plt.figure(figsize=(12.2, 6.3), facecolor="white")
    grid = fig.add_gridspec(2, 2, height_ratios=[1.15, 1.6],
                           left=0.085, right=0.985, top=0.88, bottom=0.18,
                           wspace=0.16, hspace=0.13)
    queue_limit = max(float(queues[1499:2999].max())
                      for _, queues in loaded.values())
    for column, (_, title, boundary) in enumerate(WINDOWS):
        start, end = boundary - 300, boundary + 300
        phase_ax = fig.add_subplot(grid[0, column])
        queue_ax = fig.add_subplot(grid[1, column], sharex=phase_ax)
        for track, (controller, _, color) in enumerate(METHODS):
            phases, queues = loaded[controller]
            visible = phases[start - 1:end - 1]
            for first, duration, phase_index in phase_segments(visible, start):
                phase_ax.broken_barh([(first, duration)], (track + 0.14, 0.72),
                                     facecolors=phase_color(phase_index),
                                     edgecolors="none")
            times = np.arange(start, end)
            queue_ax.plot(times, queues[start - 1:end - 1],
                          color=color, linewidth=1.55,
                          alpha=0.90, solid_capstyle="round")
        phase_ax.axvline(boundary, color="#69747f", linewidth=0.95,
                         linestyle=(0, (3, 4)), zorder=4)
        queue_ax.axvline(boundary, color="#69747f", linewidth=0.95,
                         linestyle=(0, (3, 4)), zorder=4)
        phase_ax.set_yticks([0.5, 1.5], ["Actuated", "DQN (150 m)"])
        phase_ax.set_ylim(0, 2)
        phase_ax.set_xlim(start, end)
        phase_ax.set_title(f"{title}  ·  {boundary} s", pad=10,
                           color="#39444e", fontsize=11)
        phase_ax.spines[:].set_visible(False)
        phase_ax.tick_params(axis="x", which="both", bottom=False, labelbottom=False)
        phase_ax.tick_params(axis="y", length=0, colors="#49545e", labelsize=8.5)
        if column == 1:
            phase_ax.tick_params(axis="y", labelleft=False)
        phase_ax.set_facecolor("white")
        style_axis(queue_ax)
        queue_ax.set_xticks(np.arange(start, end + 1, 100))
        queue_ax.set_xlabel("Simulation time (s)")
        queue_ax.set_ylim(0, max(1.0, queue_limit * 1.08))
        if column == 0:
            queue_ax.set_ylabel("Queue (vehicles)")
        else:
            queue_ax.tick_params(labelleft=False)
    handles = [Patch(facecolor=color, label=name)
               for name, color in zip(PHASE_NAMES, PHASE_COLORS)]
    handles.extend([Patch(facecolor=YELLOW_COLOR, label="Yellow"),
                    Patch(facecolor=ALL_RED_COLOR, label="All red")])
    handles.extend([Line2D([], [], color=color, linewidth=2, label=label)
                    for _, label, color in METHODS])
    fig.legend(handles=handles, frameon=False, ncol=4, loc="lower center",
               bbox_to_anchor=(0.535, 0.015), fontsize=8, columnspacing=1.8)
    output.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "svg", "pdf"):
        fig.savefig(output / f"fig7_signal_response_seed_{seed:04d}.{extension}",
                    dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-root", type=Path,
                        default=ROOT / "results" / "test" / "model_seed_0_comparison")
    parser.add_argument("--seed", type=int, default=2000)
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "results" / "figures")
    args = parser.parse_args()
    result_rows = read_csv(args.test_root / "test_results.csv")
    paired = {row["controller"]: row for row in result_rows
              if int(row["demand_seed"]) == args.seed
              and row["controller"] in {method[0] for method in METHODS}}
    if set(paired) != {method[0] for method in METHODS}:
        parser.error(f"Seed {args.seed} lacks paired actuated and DQN test results")
    if len({row["route_sha256"] for row in paired.values()}) != 1:
        parser.error(f"Seed {args.seed} uses different demand routes")
    loaded = {controller: load_series(args.test_root, args.seed, controller)
              for controller, _, _ in METHODS}
    rows = []
    for window, _, boundary in WINDOWS:
        for controller, _, _ in METHODS:
            phases, queues = loaded[controller]
            rows.append({"window": window, "boundary_s": boundary,
                         "controller": controller,
                         **window_metrics(phases, queues, boundary)})
    plot(loaded, args.output_dir, args.seed)
    write_table(rows, args.output_dir, args.seed)
    print(json.dumps({"status": "PASS", "seed": args.seed,
                      "output_dir": str(args.output_dir), "metrics": rows},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
