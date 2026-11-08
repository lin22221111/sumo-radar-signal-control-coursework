# SUMO 单点交叉口信号控制课程作业

这是一个可复现的 SUMO 单点交叉口课程作业代码。场景为四进口路口，每个进口设置左转、直行、右转三条专用车道。项目包含：

- 五阶段时变随机交通需求生成；
- 150 m 轨迹感知状态构造（293 维）；
- 定时控制与感应控制基线；
- DQN 强化学习环境、训练、检查点恢复和测试；
- 30 m 近端状态消融实验。

## 目录

```text
config/       实验配置
scenario/     路网、连接和信号程序
scripts/      需求、控制、RL 和 DQN 源代码
```

`results/`、`.tools/`、模型文件和临时文件不会提交到 GitHub。SUMO 安装包需要在运行机器上单独安装；`scripts/install_sumo_ubuntu.sh` 支持 Ubuntu 22.04 和 SUMO 1.28.0。

## Ubuntu 安装

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
bash scripts/install_sumo_ubuntu.sh
```

服务器若使用 CUDA，请按照 PyTorch 官方页面安装与 CUDA 版本匹配的 PyTorch；CPU 环境也可以运行小规模功能测试。

## 核心运行流程

```bash
# 1. 生成路网
python scripts/build_intersection.py

# 2. 生成一份需求
python scripts/generate_demand.py --seed 0

# 3. 运行定时和感应基线
python scripts/run_baseline.py --controller fixed_time --seed 0
python scripts/run_baseline.py --controller actuated --seed 0

# 4. 运行固定控制轨迹数据
python scripts/run_fixed_trajectory.py --seed 0

# 5. DQN 短训练（仅用于确认流程可运行）
python scripts/train_dqn.py --model-seed 0 --episodes 2 \
  --validation-every 1 --validation-count 1 \
  --output-dir results/dqn_smoke/model_seed_0
```

正式训练使用：

```bash
python scripts/train_dqn.py --model-seed 0 --output-dir results/dqn/model_seed_0
python scripts/train_dqn.py --model-seed 1 --output-dir results/dqn/model_seed_1
python scripts/train_dqn.py --model-seed 2 --output-dir results/dqn/model_seed_2
```

测试比较需要先训练 150 m 和 30 m 两种模型，之后运行：

```bash
python scripts/evaluate_dqn.py --full-model results/dqn/model_seed_0/best.pt \
  --near-model results/dqn/near_stop_30m/model_seed_0/best.pt \
  --output-dir results/test/model_seed_0_comparison
```

训练结果、测试结果和原始轨迹都写入 `results/`，该目录只保存在本地或服务器，不作为代码提交的一部分。

## 关键配置

实验参数集中在 [`config/experiment.json`](config/experiment.json)：

- 仿真步长：1 s；
- 需求时段：五个连续 900 s 阶段；
- 观测范围：停车线上游 150 m，10 个 15 m 区段；
- 信号顺序：东西直行/右转、东西左转、南北直行/右转、南北左转；
- 绿灯约束：10--60 s；黄灯 3 s；全红 1 s；
- DQN 状态维度：293；动作：保持当前相位或请求下一相位。

## 说明

这是课程作业和方法验证原型，不是生产级交通控制系统。结果应依据独立测试需求种子和保存的配置、模型及代码版本解释。项目使用 [Eclipse SUMO](https://eclipse.dev/sumo/) 和 PyTorch，请遵守相应许可证和引用要求。
