"""Compare full-trajectory and 30 m DQN training curves for one model seed."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def read_training(path: Path, model_seed: int) -> dict[str, np.ndarray]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) < 3:
        raise ValueError(f"Expected at least three training episodes in {path}")
    episodes = np.array([int(row["episode"]) for row in rows])
    if not np.array_equal(episodes, np.arange(1, len(rows) + 1)):
        raise ValueError(f"Training episodes must be consecutive from 1: {path}")
    if any(int(row["model_seed"]) != model_seed for row in rows):
        raise ValueError(f"Unexpected model seed in {path}; expected {model_seed}")
    steps = np.array([int(row["total_decisions"]) for row in rows])
    if np.any(steps <= 0) or np.any(np.diff(steps) <= 0):
        raise ValueError(f"Environment steps must increase at every episode: {path}")
    reward = np.array([float(row["reward_total"]) for row in rows])
    time_loss = np.array([float(row["mean_time_loss_s"]) for row in rows])
    if not np.isfinite(reward).all() or not np.isfinite(time_loss).all():
        raise ValueError(f"Non-finite training reward or timeLoss in {path}")
    return {"episodes": episodes, "steps": steps, "reward": reward,
            "time_loss": time_loss,
            "demand_seeds": np.array([int(row["demand_seed"]) for row in rows]),
            "route_hashes": np.array([row["route_sha256"] for row in rows])}


def rolling_mean(values: np.ndarray, window: int) -> np.ndarray:
    half = window // 2
    mean = np.empty(len(values))
    for index in range(len(values)):
        segment = values[max(0, index - half):min(len(values), index + half + 1)]
        mean[index] = segment.mean()
    return mean


def training_trend_and_spread(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """A responsive 7-episode trend and 21-episode SD of observed residuals."""
    mean = rolling_mean(values, 7)
    residual = values - mean
    half = 10
    sd = np.empty(len(values))
    for index in range(len(values)):
        segment = residual[max(0, index - half):min(len(values), index + half + 1)]
        sd[index] = segment.std(ddof=1) if len(segment) > 1 else 0.0
    return mean, sd


def save(fig: plt.Figure, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "svg", "pdf"):
        fig.savefig(destination.with_suffix(f".{extension}"), dpi=300,
                    bbox_inches="tight", facecolor="white")
    plt.close(fig)


def styled_axis(ax: plt.Axes, max_steps: int, ylabel: str) -> None:
    ax.set_facecolor("white")
    ax.set(xlim=(0, max_steps), xlabel="Environment steps", ylabel=ylabel)
    ax.set_axisbelow(True)
    ax.grid(True, color="#e4e8ec", linewidth=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#64707b")
    ax.spines["bottom"].set_color("#64707b")
    ax.tick_params(colors="#49545e", length=4, width=0.75)
    ticks = np.linspace(0, max_steps, 6)
    ax.set_xticks(ticks, ["0" if tick == 0 else f"{tick / 1000:.0f}K" for tick in ticks])


def plot_metric(runs: tuple[tuple[str, str, dict[str, np.ndarray]], ...], *,
                metric: str, ylabel: str, destination: Path) -> None:
    fig, ax = plt.subplots(figsize=(9.2, 4.95), facecolor="white")
    for label, color, run in runs:
        steps = run["steps"]
        mean, sd = training_trend_and_spread(run[metric])
        ax.fill_between(steps, mean - sd, mean + sd, color=color,
                        alpha=0.13, linewidth=0, zorder=2)
        ax.plot(steps, mean, color=color, linewidth=2.4, solid_capstyle="round",
                label=label, zorder=4)
    styled_axis(ax, max(int(run["steps"][-1]) for _, _, run in runs), ylabel)
    ax.legend(frameon=False, ncol=2,
              loc="upper center", bbox_to_anchor=(0.5, -0.19),
              handlelength=2.8, columnspacing=2.0)
    fig.subplots_adjust(left=0.105, right=0.985, top=0.95, bottom=0.22)
    save(fig, destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-training-dir", "--training-dir", type=Path,
                        default=ROOT / "results" / "dqn" / "model_seed_0")
    parser.add_argument("--near-training-dir", type=Path,
                        default=ROOT / "results" / "dqn" / "near_stop_30m" /
                                "model_seed_0--resume")
    parser.add_argument("--model-seed", type=int, default=0)
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "results" / "figures")
    args = parser.parse_args()
    full = read_training(args.full_training_dir / "training.csv", args.model_seed)
    near = read_training(args.near_training_dir / "training.csv", args.model_seed)
    if not np.array_equal(full["episodes"], near["episodes"]):
        parser.error("150 m and 30 m runs must contain the same training episodes")
    if not np.array_equal(full["demand_seeds"], near["demand_seeds"]):
        parser.error("150 m and 30 m runs must use the same demand seeds in the same order")
    if not np.array_equal(full["route_hashes"], near["route_hashes"]):
        parser.error("150 m and 30 m runs must use identical demand routes")
    plt.rcParams.update({"font.family": "DejaVu Serif", "font.size": 10,
                         "axes.labelsize": 10, "xtick.labelsize": 9,
                         "ytick.labelsize": 9, "legend.fontsize": 8.5,
                         "figure.dpi": 150, "savefig.dpi": 300})
    suffix = f"model_seed_{args.model_seed}"
    runs = (("DQN (150 m)", "#20a6ac", full),
            ("DQN (30 m)", "#d81b80", near))
    plot_metric(runs, metric="reward", ylabel="Episode reward",
                destination=args.output_dir / f"fig5_dqn_reward_{suffix}")
    plot_metric(runs, metric="time_loss", ylabel="Mean timeLoss (s/vehicle)",
                destination=args.output_dir / f"fig6_dqn_time_loss_{suffix}")
    print(json.dumps({"status": "PASS", "model_seed": args.model_seed,
                      "training_episodes": len(full["episodes"]),
                      "full_environment_steps": int(full["steps"][-1]),
                      "near_environment_steps": int(near["steps"][-1]),
                      "output_dir": str(args.output_dir)}, indent=2))


if __name__ == "__main__":
    main()
