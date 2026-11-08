# 传统控制基线

## 运行命令

需求文件和 SUMO 路网保持不变，只替换控制策略：

```ash
python scripts/run_baseline.py --controller fixed_time --seed 0
python scripts/run_baseline.py --controller actuated --seed 0
python scripts/check_baselines.py --seed 0
```

输出目录分别是 `results/baseline/seed_0000/fixed_time/` 和 `results/baseline/seed_0000/actuated/`。两种控制器共用 `SignalController` 的安全执行器：绿灯最短 10 s、最长 60 s，每次换相固定经过 3 s 黄灯和 1 s 全红，相位顺序固定为 `EW_through_right → EW_left → NS_through_right → NS_left`。

## 定时控制

绿灯时长固定为 25、10、20、10 s。控制器只在达到目标绿灯时长时请求下一相位；真正换相仍由安全执行器完成。因此任何控制器都不会跳过黄灯/全红，也不会在最短绿灯前切换。

## 感应控制

每 5 s 检查一次当前相位对应的进口车道：

- 检测停车线上游 50 m 内是否有车辆；
- 检查最近 3 s 是否有车辆进入该检测范围；
- 当前绿灯已达到 10 s 后，若仍有车辆且近期有到达则保持，否则请求下一相位；
- 60 s 达到最长绿灯时强制进入黄灯。

验证集比较了 `gap=3 s/lookback=50 m`、`gap=5 s/lookback=50 m` 和 `gap=3 s/lookback=30 m`。预先指定的 3 s、50 m 在 `seed=1000–1004` 上表现最好，因此冻结为正式感应基线参数。`actuated_extension_s=5 s` 保留在配置中用于后续扩展控制器；当前感应策略按 5 s 决策间隔续绿，不额外修改 SUMO 相位时长。

## 验收

`check_baselines.py` 会检查：

- 定时和感应使用同一需求 route 文件与同一实验配置；
- 所有换相依次前进一个 SUMO 相位，绿灯在 10–60 s 内；
- 黄灯恰为 3 s，全红恰为 1 s，绿灯状态不含黄灯字符；
- 两个控制器五阶段仿真均完成，未完成车辆数为 0，通行车辆数等于计划车辆数；
- 逐车、车道、区段、293 维状态和阶段指标均通过轨迹一致性检查。

### 验证集结果

| 控制器 | 验证种子 | 平均 time loss (s/车) | 平均排队 (辆) | 未完成车辆 |
| --- | --- | ---: | ---: | ---: |
| fixed_time | 1000–1004 | 27.18 | 5.40 | 0 |
| actuated, 3 s / 50 m | 1000–1004 | 24.83 | 4.79 | 0 |

指标只用于选择基线参数，不是最终测试结论。最终测试仍需使用冻结参数和 `2000–2019` 测试需求种子。
