# 论文三线表导出

表 1 使用独立测试需求种子 `2000–2019` 的四类控制器结果。延误是每个 seed 的已完成车辆平均 `timeLoss`；平均排队为需求时段 `1–4500 s` 的逐秒平均，最大排队为该时段逐秒最大值；停车/车是停车线上游 150 m 检测范围内的停车事件总数除以已插入车辆数；未完成为 20 次运行的合计。除未完成外，每格报告 20 个 seed 的均值 ± 样本标准差。最后一列只对主指标延误计算相对定时控制的配对差 95% bootstrap 区间（固定随机种子，10000 次重抽样）。

表 2 按车辆的计划出发时刻分到五个阶段，先求每个 seed 的阶段车辆平均 `timeLoss`，再报告 20 个 seed 的均值 ± 样本标准差。两张表的统计单位都是需求 seed；当前 DQN 只包含模型初始化种子 0，表中标准差不代表不同模型初始化的波动。

旧版 RL 逐车文件没有 `stop_events_in_detector` 字段。上传更新后，先运行以下命令补采；它会重放两个 RL 模型并验证轨迹、完成数与 `timeLoss`，已有完整字段的文件会跳过：

```bash
cd /root/autodl-tmp/SUMO-ubuntu
python scripts/collect_rl_plot_data.py \
  --test-root results/test/model_seed_0_comparison \
  --full-model results/dqn/model_seed_0/best.pt \
  --near-model results/dqn/near_stop_30m/model_seed_0--resume/best.pt
python scripts/export_paper_tables.py \
  --test-root results/test/model_seed_0_comparison \
  --output-dir results/tables
```

输出为 `table1_overall.tex`、`table2_stage_time_loss.tex`，以及对应 CSV。把两个 `.tex` 上传到 Overleaf 项目的 `tables/` 目录，并在正文相应位置使用 `\input{tables/table1_overall}` 和 `\input{tables/table2_stage_time_loss}`。当前 `main.tex` 已引入 `booktabs`，无需额外宏包。若某个 seed 的逐秒、逐车文件缺失或与 `test_results.csv` 不一致，导出脚本会报错，不会生成部分结果。
