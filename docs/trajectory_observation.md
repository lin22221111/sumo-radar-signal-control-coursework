# TraCI 轨迹感知与定时控制基线

## 运行

先生成需求，再运行定时信号下的逐秒记录：

```ash
python scripts/generate_demand.py --seed 0
python scripts/run_fixed_trajectory.py --seed 0
python scripts/check_trajectory.py --seed 0
```

结果在 `results/trajectory/seed_0000/fixed_time/`。`run_fixed_trajectory.py` 用已有 `demand.sumocfg` 启动 SUMO，路网中的静态信号程序按 25、10、20、10 s 绿灯运行，每次换相经过 3 s 黄灯和 1 s 全红。TraCI 每推进 1 s 采样一次。需求结束后继续运行到车辆清空，最长由 `demand.sumocfg` 限定为 5400 s。

## 检测与状态口径

- 只观察 12 条进口车道。`E_in_0` 表示东侧进入路口的右转车道；SUMO 车道索引 0/1/2 对应右转/直行/左转。项目固定状态顺序由 `config/experiment.json` 的 `state.lane_order` 给定：E、W、N、S，每个进口左、直、右。
- 车辆到停车线的距离为 `进口车道实际长度 - TraCI lanePosition`。仅保留 `0 <= 距离 < 150 m` 的车辆；出口车道和路口内部连接不参与状态。
- `bin_index=0` 表示停车线前 `0–15 m`，`bin_index=9` 表示 `135–150 m`。空区段平均速度记 0。
- 排队定义为检测区内速度 `<= 0.1 m/s`；`stopped_duration_s` 是同一车辆连续满足此条件的采样秒数，重新行驶时归零；`sum_stopped_duration_s` 是车道内车辆该值之和。
- `acceleration_m_s2` 用当前/上一观测速度差除以采样间隔估计。车辆首次进入检测区时，因缺少上一观测速度记 0。`sumo_acceleration_m_s2` 则直接来自 TraCI `vehicle.getAcceleration()`，供核对。`waiting_time_s` 直接读取 SUMO `vehicle.getWaitingTime()`。后两者属于仿真真值字段，**不进入 293 维 RL 状态**。
- 每个采样时刻的状态为：12 车道 × 10 区段 ×（车辆数、平均速度）= 240 维；12 车道 ×（车辆数、排队数、平均速度、停止持续时间之和）= 48 维；4 维当前绿灯组 one-hot；1 维当前绿灯已持续时间。黄灯与全红期间 one-hot 全为 0、绿灯时间为 0；详细灯色在 `phases.csv` 中。
- `states.csv` 的 `state_000` 至 `state_292` 是未归一化的原始输入。每一维的车道、区段、特征、单位见 `state_schema.json`。后续 RL 训练需在模型输入侧按固定物理尺度或训练集统计量归一化。

## 输出文件

| 文件 | 用途 |
| --- | --- |
| `trajectories.csv` | 每秒、每辆检测区车辆的 ID、车道、停车线距离、速度、估计加速度、SUMO 等待时间、连续停止时长、排队标记、停车事件和区段编号 |
| `bin_stats.csv` | 每秒、每条进口车道、每个 15 m 区段的车辆数和平均速度；即使为空也保留一行 |
| `lane_stats.csv` | 每秒、每条进口车道的车辆数、排队数、平均速度、连续停止时长之和 |
| `states.csv` / `state_schema.json` | 每秒 293 维状态及其索引说明，供后续 RL 输入和检查 |
| `intervals.csv` | 每秒检测区总车辆数、排队数、平均速度、SUMO 等待时间之和、停车事件、停止车秒和过路口/到达终点车辆数 |
| `minute_metrics.csv` | 75 个需求分钟的平均/最大排队、检测区平均速度、过路口/到达终点数及停车事件；方便画需求与控制效果时间序列 |
| `phases.csv` | 每秒信号相位、灯色、当前绿灯时长和通行量 |
| `trips.csv` / `tripinfo.xml` | 逐车计划出发时刻与阶段、实际出发/到达时刻、旅行时间、等待、time loss、出发延迟及检测区停车次数等 |
| `summary.json` | 全程数量及五个阶段的平均排队、最大排队、通行量、time loss、旅行时间等 |
| `run_metadata.json` | SUMO/Python 版本、配置与需求文件哈希、种子、采样时间范围 |

`throughput_vehicles` 的口径是车辆第一次进入任一 `*_out` 出口道路，即驶出路口；`arrived_vehicles` 是车辆到达 200 m 外的路线终点。两个事件相隔一段行驶时间，不应混用。五阶段的排队、速度和通行量按**发生时刻**分组；逐车 time loss、等待与旅行时间按**计划出发阶段**分组。阶段窗口只覆盖 `0–4500 s`；清空尾段在逐秒文件中保留，但不进入五阶段均值。

## 验收

`check_trajectory.py` 核对：每秒 120 个区段和 12 条车道的计数与状态向量一致；所有轨迹在 150 m 内且区段编号正确；293 维状态结构正确；过路口总量与逐秒统计一致。该脚本不检验雷达噪声，也不替代高峰容量与 150 m 队列溢出检查。
