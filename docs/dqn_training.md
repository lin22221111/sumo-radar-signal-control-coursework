# DQN 训练与恢复

训练入口是 `scripts/train_dqn.py`。使用现有 293 维轨迹状态和两个动作，网络为 `293 → 256 → 256 → 2`。安全相位仍由 `TrafficSignalEnv` 控制。训练需求种子循环使用 0–99；模型初始化种子分别为 0、1、2。验证仅使用 1000–1004，按全部完成且无碰撞、无传送时的车辆加权平均 `timeLoss` 选择 `best.pt`。测试种子 2000–2019 不参与训练或选模。

## 安装与短试训

先在服务器现有 Conda 环境中检查 PyTorch，再按 [PyTorch 官方安装页面](https://pytorch.org/get-started/locally/) 给出的 Linux、pip、当前 CUDA 版本命令安装。SUMO 已在原环境安装时无需重装。`numpy` 也必须可导入。

```bash
cd /root/autodl-tmp/SUMO-ubuntu
conda activate /root/autodl-tmp/conda-sumo-rl
python -c "import torch, numpy; print(torch.__version__, torch.cuda.is_available())"
python scripts/check_dqn.py
python scripts/train_dqn.py --model-seed 0 --episodes 2 --validation-every 1 --validation-count 1 --output-dir results/dqn_smoke/model_seed_0
python scripts/train_dqn.py --model-seed 0 --episodes 3 --validation-every 1 --validation-count 1 --output-dir results/dqn_smoke/model_seed_0 --resume
```

短试训的 `validation-count=1` 只用于检查流程，不作为研究结果。若要在另一目录正式训练，使用完整验证集：

若 `results/demand` 是从 Windows 上传的，训练环境会在发现旧配置中的路网路径不可用时重写该种子的 `demand.sumocfg`，保留原 `demand.rou.xml`。为了统一所有需求文件的路径，正式训练前也可在服务器重新运行需求生成器。

```bash
python scripts/train_dqn.py --model-seed 0 --output-dir results/dqn/model_seed_0
python scripts/train_dqn.py --model-seed 1 --output-dir results/dqn/model_seed_1
python scripts/train_dqn.py --model-seed 2 --output-dir results/dqn/model_seed_2
```

默认每个模型种子训练 300 回合，每 20 回合验证一次。中断后，原命令加 `--resume`。恢复时 `--episodes` 表示目标总回合数，不能小于已经完成的回合数。按回合边界保存；若在一个回合中断，重新执行这个回合。`latest.pt` 保存网络、目标网络、优化器、经验池、决策数、随机数状态和日志。`best.pt` 仅含验证表现最好的网络及其配置标识。`training.csv` 和 `validation.json` 供查看进度。训练时不输出逐秒轨迹大文件。

恢复会核对配置、相关源文件、路网、模型种子和验证计划的哈希或取值；同一需求种子再次出现时也会核对 route 文件哈希。若上述内容改变，应使用新输出目录重新训练。请保留 `latest.pt`、`best.pt` 和项目中的 `results/demand`，它们是继续训练和复现实验的关键文件。`latest.pt` 使用 PyTorch pickle 格式，只加载自己生成的文件。

短试训验收：`check_dqn.py` 输出 `PASS`；两次训练分别完成 2 和 3 个回合；`results/dqn_smoke/model_seed_0/` 出现 `latest.pt`、`best.pt`、`training.csv`、`validation.json`；最后一次输出 `completed_episodes=3` 且回合没有未完成车辆。真实 SUMO 集成验收需以服务器输出为准。
