# 强化学习环境接口

## 最小运行示例

```ash
python scripts/run_random_rl.py --seed 0 --policy-seed 0
python scripts/check_rl_environment.py
```

`run_random_rl.py` 使用固定的需求种子和随机策略种子，完成一个五阶段回合，保存结果至 `results/rl_smoke/seed_0000.json`，并保存相位转换日志。环境模块是 `scripts/rl_environment.py` 的 `TrafficSignalEnv`，使用与 Gymnasium 相同的返回形式，但无需安装 Gymnasium。

## 接口

```python
with TrafficSignalEnv() as env:
    state, info = env.reset(seed=0)
    done = False
    while not done:
        action = 0  # 0=保持当前绿灯，1=请求下一相位
        next_state, reward, terminated, truncated, info = env.step(action)
        state = next_state
        done = terminated or truncated
```

`state` 是 293 维未归一化向量，顺序与 `config/experiment.json` 及 `state_schema.json` 一致：12 条进口车道 × 10 区段 ×（车辆数、平均速度），再加每车道 4 个汇总特征、4 维相位 one-hot 和当前绿灯时长。所有信息只来自停车线上游 150 m 内当前及此前的车辆轨迹；SUMO 原生等待时间和未来需求不进入状态。

`reward` 在上一次决策到本次返回之间累计，按配置计算：

```text
reward = -(1.0 × 新增停止车秒 + 0.5 × 排队车秒 + 5.0 × 新停车事件数)
```

两个“车秒”指标在目前的逐秒检测定义下，均等于该时间段内检测区速度 ≤0.1 m/s 的车辆数逐秒求和，因此合计权重为 1.5；仍分别保留在 `info["reward_components"]`，以便后续调整奖励定义或权重。`new_stop_events` 是车辆由行驶转为停止的次数。

## 决策时间与安全约束

环境仅在全局 5 s 刻度且处于绿灯时接收动作。一次 `step` 在内部逐秒推进 SUMO，遇到黄灯和全红会继续推进，直到下一个合法决策点或回合结束。动作不能直接设置 SUMO 灯色。

相位依次为 `EW_through_right → EW_left → NS_through_right → NS_left`。请求换相在当前绿灯未满 10 s 时无效；达到 60 s 即使动作是保持也会强制换相；每次换相必须经过 3 s 黄灯和 1 s 全红。`env.transitions` 记录全部相位边界，环境还逐秒核对 TraCI 实际相位与安全执行器的内部相位。

`terminated=True` 表示需求已在 4500 s 结束，且 SUMO 中车辆已全部清空。`truncated=True` 表示达到 5400 s 清空上限；此时 `info["unfinished_vehicle_count"]` 保留未完成数。`info` 还包含仿真时间、相位、已到达车辆数、需求 route 哈希、碰撞与传送计数。训练脚本必须把 `terminated` 和 `truncated` 区分开，不能把超时当作正常完成。

## 验收结果

`seed=0`、`policy_seed=0` 的随机策略完成 1216/1216 辆车，未完成车辆、碰撞、传送均为 0。极端策略验收中，“始终保持”触发 73 次最长绿灯强制换相；“始终请求切换”的 605 次过早请求被忽略。所有转换符合最短/最长绿灯、黄灯、全红和固定相位顺序。
