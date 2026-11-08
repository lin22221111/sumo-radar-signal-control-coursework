# 实验结果绘图

绘图需要完整测试已经完成，并且为两个 RL 控制器补采逐秒队列和逐车 `timeLoss`：

```bash
python scripts/collect_rl_plot_data.py \
  --full-model results/dqn/model_seed_0/best.pt \
  --near-model results/dqn/near_stop_30m/model_seed_0--resume/best.pt
```

该命令会重放测试种子 `2000–2019` 的两个 `best.pt`，校验 route 哈希、到达数和总 `timeLoss` 与 `test_results.csv` 一致，然后保存每个种子的 `intervals.csv` 和 `trips.csv`。中断后重跑会跳过已补采的控制器目录。

随后生成四类图：

```bash
python scripts/plot_results.py \
  --test-root results/test/model_seed_0_comparison \
  --demand-root results/demand \
  --demand-seed 2000 \
  --output-dir results/figures
```

只重绘某一张图可加 `--only fig1`、`--only fig2`、`--only fig3` 或 `--only fig4`。

输出 `fig1`–`fig4` 的 `.png`、`.svg` 和 `.pdf`，以及图 4 的 `stage_time_loss_mean.csv`：

1. 指定需求种子的五阶段计划流量、随机实现流量和 SUMO 实际插入流量；边界为 900、1800、2700、3600 s；
2. 五阶段在不同测试种子下的需求随机性，分别输出两张图：箱线图以相对配置流量的百分比偏差展示计划与生成流量，阶段标签标注配置流量；热图展示每个 seed 的生成流量与配置流量之差（veh/h）。两图均与控制方法无关；
3. 定时、感应和完整 150 m DQN 在相同测试种子上的平均排队时间序列；先对每个 seed 的逐秒队列做 61 s 居中平滑，再绘制跨 seed 的均值实线及 ±1 个标准差淡色带。标准差表示不同需求种子的离散程度，不是均值的置信区间。浅灰虚线标出阶段边界；图中不显示 30 m 消融或彩色分析窗口；
4. `fig4_stage_time_loss`：定时、感应和完整 150 m DQN 在五个阶段分别计算的每车平均 `timeLoss`，以三组并列柱状图展示；保留两个低流量和两个平峰阶段。图中不显示 30 m 消融或误差信息。

图 4 先对每个种子、每个阶段求车辆平均 `timeLoss`，再对测试种子取均值。`stage_time_loss_mean.csv` 保存这 15 个柱子的数值，不计算标准差或 bootstrap。
图 2 的数据仅取 `results/demand/seed_*/demand_curve.csv`：每个 seed 的每个阶段先对 15 个分钟流量求平均，随后比较 20 个 seed 的分布。`fig2_seed_stage_flow_boxplot` 与 `fig2_seed_stage_flow_heatmap` 各输出 PNG、SVG、PDF；`fig2_seed_stage_flow.csv` 保留所有点的原始 veh/h 数值。

## DQN 模型种子 0 的训练诊断图

```bash
python scripts/plot_dqn_training.py \
  --full-training-dir results/dqn/model_seed_0 \
  --near-training-dir results/dqn/near_stop_30m/model_seed_0--resume \
  --model-seed 0 \
  --output-dir results/figures
```

单独生成 `fig5_dqn_reward_model_seed_0` 和 `fig6_dqn_time_loss_model_seed_0` 的 PNG、SVG、PDF。每张图分别显示真实训练日志中的 `DQN (150 m)` 和 `DQN (30 m)`，横轴使用各自累计的 `total_decisions`（环境决策步数），纵轴分别为每回合累计 reward 和平均 `timeLoss`。脚本会核对两次训练的回合数、需求种子顺序及路线哈希，条件不一致时不生成对比图。每条主线为 7 回合居中滚动均值，淡色带为原始回合值相对该趋势的残差在 21 回合窗口内的 ±1 样本标准差；它只表示单次训练的局部波动，不是不同模型初始化种子的标准差或置信区间。图中不显示原始回合细线或验证集 `timeLoss`。训练 reward 越接近 0 越好，`timeLoss` 越低越好。
