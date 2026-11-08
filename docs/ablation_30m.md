# 30 m 近端状态消融

本消融只改变 DQN 的可见状态：保留每车道停车线上游 `0 <= distance < 30 m` 的两个 15 m 区段；`30–150 m` 的八个区段全部置零。每条车道的车辆数、排队数、平均速度及停止持续时间之和，都从近端车辆重新计算。停止持续时间从车辆进入 30 m 范围后开始累计，因此不会通过此前在远端的轨迹泄漏信息。相位 one-hot 与绿灯时长不变，输入仍为 293 维。

环境的路网、需求、动作、奖励、相位安全约束、网络结构、归一化、经验池和训练预算与完整 150 m 模型相同。奖励仍按 150 m 检测范围计算，以便只比较观测范围的影响。训练需求种子仍为 0–99，验证种子仍为 1000–1004，模型种子 0；用户已取消本轮的模型种子 1、2。消融模型从随机初始化开始，不能加载完整状态模型的 `best.pt` 或 `latest.pt`。

先在服务器上传更新包，并在项目目录执行：

```bash
python scripts/check_ablation.py
python scripts/run_random_rl.py --seed 0 --policy-seed 0 --observation-mode near_stop_30m
python scripts/train_dqn.py --model-seed 0 --observation-mode near_stop_30m \
  --episodes 2 --validation-every 1 --validation-count 1 --smoke-run \
  --output-dir results/dqn_smoke/near_stop_30m_model_seed_0
```

上面的两回合训练只用于服务器集成检查，不作为消融结论。通过后，用独立目录执行完整 300 回合训练：

```bash
python scripts/train_dqn.py --model-seed 0 --observation-mode near_stop_30m \
  --output-dir results/dqn/near_stop_30m/model_seed_0
```

中断后在相同命令末尾添加 `--resume`。完整模型的 `results/dqn/model_seed_0/` 不受消融训练覆盖。完成后保留消融模型的 `best.pt`、`latest.pt`、`training.csv`、`validation.json`，并用独立测试需求种子 2000–2019 与完整模型及传统基线做配对评价。验证集最高分只用于选模型，不作为最终研究结论。
