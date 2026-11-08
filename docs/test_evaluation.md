# 独立测试与完整模型、30 m 消融比较

训练完成后，使用 `best.pt` 在测试需求种子 `2000–2019` 上评估。测试需求不参与训练或验证选模；固定时间和感应控制在每个相同种子上运行，因此是配对比较。脚本会生成测试需求（如果尚未生成），运行四个控制器，并写入每个种子的结果、总体均值和相对固定控制的配对差值。

先确认两个模型文件实际存在：

```bash
find results/dqn -name best.pt -print
```

完整模型通常是 `results/dqn/model_seed_0/best.pt`。如果消融训练命令中把 `--resume` 误写进了输出目录，消融模型可能位于 `results/dqn/near_stop_30m/model_seed_0--resume/best.pt`；以 `find` 的实际输出为准。

运行完整测试：

```bash
python scripts/evaluate_dqn.py \
  --full-model results/dqn/model_seed_0/best.pt \
  --near-model results/dqn/near_stop_30m/model_seed_0--resume/best.pt \
  --output-dir results/test/model_seed_0_comparison
```

若 `find` 显示的消融路径不同，替换 `--near-model` 后再执行。首次运行会生成 `results/demand/seed_2000` 至 `seed_2019`，并运行 20×4 次 SUMO 回合，可能需要较长时间。输出包括：

- `test_results.csv`：每个测试种子、每个控制器的车辆数、`timeLoss`、完成数和未完成数；
- `test_summary.json`：各控制器均值、标准差、未完成总数，以及相对定时控制的逐种子配对差值。

每完成一个测试种子，`test_results.csv` 就会更新一次。若连接中断，在同一目录重新执行同一命令，会跳过已完整写入的种子；模型文件、配置或测试种子范围改变时会拒绝混用旧结果。`evaluation_manifest.json` 记录模型文件的哈希。正式测试应直接使用全部 20 个种子，不根据中途输出改变模型或参数。

重点检查：所有控制器的未完成车辆为 0；`full_trajectory` 和 `near_stop_30m` 都来自各自的 `best.pt`；四种控制器使用相同的测试需求文件。测试结束后才能报告完整状态和 30 m 消融的性能差异。单个模型种子只能给出一次初始化结果，不能估计模型种子方差。
