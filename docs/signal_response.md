# 需求转换窗口的相位动态与排队响应

图和表只比较同一测试需求种子下的感应控制与完整轨迹 DQN。图的左侧展示 `[1500,2100)` s，中央虚线为 `1800 s` 的平峰到高峰边界；右侧展示 `[2400,3000)` s，中央虚线为 `2700 s` 的高峰到平峰边界。每个面板上半部分是真实逐秒相位：四种绿灯各用一种颜色，黄色表示 3 s 黄灯，灰色表示 1 s 全红；下半部分是同时间段的逐秒排队车辆数。两个队列面板使用同一纵轴范围。实验配置并没有“低流量直接进入高峰”的边界；图中按实际五阶段配置标注为“平峰到高峰”。

默认使用预先指定的测试种子 `2000`，避免根据图形效果事后挑选。表格列出每个边界前后各 300 s 的平均排队、边界后 300 s 的最大排队和换相次数，以及边界后最后 60 s 平均排队减最初 60 s 平均排队。换相定义为绿灯进入黄灯。首次换相时距是从边界到其后的第一次绿灯转黄灯；它可能受到边界时刻所处相位影响，不能单独证明控制器及时响应。判断响应还应结合排队曲线的峰值和回落速度，并与 20 个种子的总体测试结果交叉验证。

服务器上先上传本次增量包，再补采 DQN 的逐秒相位：

```bash
cd /root/autodl-tmp/SUMO-ubuntu
python scripts/collect_rl_plot_data.py \
  --test-root results/test/model_seed_0_comparison \
  --full-model results/dqn/model_seed_0/best.pt \
  --near-model results/dqn/near_stop_30m/model_seed_0--resume/best.pt
python scripts/plot_signal_response.py \
  --test-root results/test/model_seed_0_comparison \
  --seed 2000 \
  --output-dir results/figures
```

第一条命令只重放缺少逐秒相位文件的 RL 测试运行，并校验 route 哈希、到达车辆数与 `timeLoss`；已有完整记录的运行会跳过。感应控制的 `phases.csv` 和 `intervals.csv` 已由原测试程序保存。输出包括 `fig7_signal_response_seed_2000` 的 PNG、SVG、PDF，以及 `signal_response_seed_2000.csv` 和可直接放入 Overleaf 的 `signal_response_seed_2000.tex`。该图只代表种子 2000 的典型案例，不是 20 个种子的统计均值。
