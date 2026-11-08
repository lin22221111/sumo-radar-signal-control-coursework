"""Export paired test metrics and five-stage timeLoss as Overleaf booktabs tables."""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = (
    ("fixed_time", r"定时"),
    ("actuated", r"感应"),
    ("full_trajectory", r"DQN 150~m"),
    ("near_stop_30m", r"DQN 30~m"),
)
STAGES = (
    ("low_1", "低流量1", 0, 900),
    ("medium_1", "平峰1", 900, 1800),
    ("high", "高峰", 1800, 2700),
    ("medium_2", "平峰2", 2700, 3600),
    ("low_2", "低流量2", 3600, 4500),
)


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def mean_sd(values: list[float]) -> tuple[float, float]:
    return statistics.mean(values), statistics.stdev(values) if len(values) > 1 else 0.0


def paired_bootstrap_ci(differences: list[float], *, repeats: int = 10000) -> tuple[float, float]:
    rng = random.Random(20261103)
    n = len(differences)
    means = sorted(sum(differences[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(repeats))
    return means[int(0.025 * repeats)], means[int(0.975 * repeats)]


def latex_mean_sd(values: list[float]) -> str:
    mean, sd = mean_sd(values)
    return rf"{mean:.2f}$\pm${sd:.2f}"


def collect(test_root: Path, expected_seed_count: int) -> tuple[list[int], dict]:
    result_rows = read_csv(test_root / "test_results.csv")
    controllers = {key for key, _ in CONTROLLERS}
    by_run: dict[tuple[int, str], dict] = {}
    route_by_seed: dict[int, str] = {}
    for row in result_rows:
        seed = int(row["demand_seed"])
        controller = row["controller"]
        if controller not in controllers or (seed, controller) in by_run:
            raise ValueError(f"Unexpected or duplicate controller row: {seed}, {controller}")
        route = row["route_sha256"]
        if seed in route_by_seed and route_by_seed[seed] != route:
            raise ValueError(f"Demand route differs within seed {seed}")
        route_by_seed[seed] = route
        by_run[(seed, controller)] = row
    seeds = sorted(route_by_seed)
    if len(seeds) != expected_seed_count or len(by_run) != expected_seed_count * len(controllers):
        raise ValueError(f"Expected {expected_seed_count} paired seeds and four controllers; "
                         f"found {len(seeds)} seeds and {len(by_run)} runs")
    if seeds != list(range(2000, 2000 + expected_seed_count)):
        raise ValueError(f"Unexpected test seeds: {seeds}")

    metrics = {}
    for seed in seeds:
        for controller in controllers:
            result = by_run[(seed, controller)]
            folder = test_root / f"seed_{seed:04d}" / controller
            intervals = read_csv(folder / "intervals.csv")
            trips = read_csv(folder / "trips.csv")
            if not intervals or not trips:
                raise ValueError(f"Empty metrics file in {folder}")
            if "stop_events_in_detector" not in trips[0]:
                raise ValueError(f"Missing stop_events_in_detector in {folder / 'trips.csv'}; "
                                 "rerun collect_rl_plot_data.py with the update")
            queue_by_time = {int(float(row["time_s"])): float(row["queue_count"])
                             for row in intervals}
            if any(time not in queue_by_time for time in range(1, 4501)):
                raise ValueError(f"Incomplete 1–4500 s queue series in {folder}")
            planned = int(result["planned_vehicle_count"])
            arrived = int(result["arrived_vehicle_count"])
            unfinished = int(result["unfinished_vehicle_count"])
            completed = [row for row in trips if float(row["arrival_s"]) >= 0]
            if len(trips) != planned or len(completed) != arrived or planned - arrived != unfinished:
                raise ValueError(f"Vehicle counts disagree with test_results.csv in {folder}")
            if not completed:
                raise ValueError(f"No completed vehicles in {folder}")
            delay = statistics.mean(float(row["time_loss_s"]) for row in completed)
            if abs(delay - float(result["mean_time_loss_s"])) > 1e-5:
                raise ValueError(f"timeLoss disagrees with test_results.csv in {folder}")
            stage_means = {}
            for name, _, start, end in STAGES:
                stage_trips = [row for row in completed
                               if start <= float(row["planned_depart_s"]) < end]
                if not stage_trips:
                    raise ValueError(f"No completed vehicles in {name}: {folder}")
                stage_means[name] = statistics.mean(float(row["time_loss_s"])
                                                    for row in stage_trips)
            queues = [queue_by_time[time] for time in range(1, 4501)]
            metrics[(seed, controller)] = {
                "delay_s": delay,
                "mean_queue": statistics.mean(queues),
                "max_queue": max(queues),
            "stops_per_vehicle": sum(float(row["stop_events_in_detector"])
                                         for row in trips) / len(trips),
                "unfinished": unfinished,
                "stage_means": stage_means,
            }
    return seeds, metrics


def write_tables(seeds: list[int], metrics: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    summaries = []
    stages = []
    overall_lines = [
        r"\begin{table}[htbp]", r"\centering\scriptsize",
        r"\caption{四种控制方法在20个测试需求种子上的总体性能}",
        r"\label{tab:overall}",
        r"\begin{tabular}{lcccccc}", r"\toprule",
        r"方法 & \shortstack{延误\\(s/车)} & \shortstack{平均排队\\(辆)} & \shortstack{最大排队\\(辆)} & \shortstack{停车\\(次/车)} & \shortstack{未完成\\(辆)} & \shortstack{配对延误差95\%区间\\(s/车)} \\",
        r"\midrule",
    ]
    stage_lines = [
        r"\begin{table}[htbp]", r"\centering\small",
        r"\caption{五个交通需求阶段的平均\texttt{timeLoss}（s/车）}",
        r"\label{tab:stage-time-loss}",
        r"\begin{tabular}{lccccc}", r"\toprule",
        r"方法 & 低流量1 & 平峰1 & 高峰 & 平峰2 & 低流量2 \\",
        r"\midrule",
    ]
    for controller, label in CONTROLLERS:
        rows = [metrics[(seed, controller)] for seed in seeds]
        delays = [row["delay_s"] for row in rows]
        if controller == "fixed_time":
            ci_text = "--"
        else:
            differences = [metrics[(seed, controller)]["delay_s"] -
                           metrics[(seed, "fixed_time")]["delay_s"] for seed in seeds]
            low, high = paired_bootstrap_ci(differences)
            ci_text = rf"[{low:.2f}, {high:.2f}]"
        overall_lines.append(" & ".join([
            label, latex_mean_sd(delays),
            latex_mean_sd([row["mean_queue"] for row in rows]),
            latex_mean_sd([row["max_queue"] for row in rows]),
            latex_mean_sd([row["stops_per_vehicle"] for row in rows]),
            str(sum(row["unfinished"] for row in rows)), ci_text,
        ]) + r" \\")
        summaries.append({
            "controller": controller, "seed_count": len(seeds),
            "mean_delay_s": mean_sd(delays)[0], "sd_delay_s": mean_sd(delays)[1],
            "mean_queue": mean_sd([row["mean_queue"] for row in rows])[0],
            "sd_queue": mean_sd([row["mean_queue"] for row in rows])[1],
    "mean_max_queue": mean_sd([row["max_queue"] for row in rows])[0],
            "sd_max_queue": mean_sd([row["max_queue"] for row in rows])[1],
            "mean_stops_per_vehicle": mean_sd([row["stops_per_vehicle"] for row in rows])[0],
            "sd_stops_per_vehicle": mean_sd([row["stops_per_vehicle"] for row in rows])[1],
            "unfinished_total": sum(row["unfinished"] for row in rows),
            "paired_delay_ci95": ci_text,
        })
        stage_cells = []
        for stage, _, _, _ in STAGES:
            values = [row["stage_means"][stage] for row in rows]
            stage_cells.append(latex_mean_sd(values))
            stages.append({"controller": controller, "stage": stage,
                           "mean_time_loss_s": mean_sd(values)[0],
                           "sd_time_loss_s": mean_sd(values)[1], "seed_count": len(seeds)})
        stage_lines.append(" & ".join([label, *stage_cells]) + r" \\")
    overall_lines.extend([
        r"\bottomrule", r"\end{tabular}",
        r"\par\vspace{2pt}\footnotesize 各指标为20个需求种子的均值$\pm$样本标准差；未完成为20次运行合计。"
        r"配对区间为同一需求种子相对定时控制的平均延误差，采用10000次配对bootstrap。"
        r"排队仅统计需求时段0--4500~s，停车为150~m检测范围内每辆已插入车的停车次数。",
        r"\end{table}",
    ])
    stage_lines.extend([
        r"\bottomrule", r"\end{tabular}",
        r"\par\vspace{2pt}\footnotesize 每辆车按计划出发时刻归入相应阶段；先计算每个需求种子的阶段车辆均值，"
        r"再报告20个种子的均值$\pm$样本标准差。",
        r"\end{table}",
    ])
    (output_dir / "table1_overall.tex").write_text("\n".join(overall_lines) + "\n", encoding="utf-8")
    (output_dir / "table2_stage_time_loss.tex").write_text("\n".join(stage_lines) + "\n", encoding="utf-8")
    for name, rows in (("table1_overall.csv", summaries),
                       ("table2_stage_time_loss.csv", stages)):
        with (output_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-root", type=Path,
                        default=ROOT / "results" / "test" / "model_seed_0_comparison")
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "results" / "tables")
    args = parser.parse_args()
    seeds, metrics = collect(args.test_root, expected_seed_count=20)
    write_tables(seeds, metrics, args.output_dir)
    print(json.dumps({"status": "PASS", "seed_count": len(seeds),
                      "output_dir": str(args.output_dir)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
