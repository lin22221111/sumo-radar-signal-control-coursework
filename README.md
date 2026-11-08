# SUMO 单点交叉口场景

本目录按 [`docs/experiment_spec.md`](docs/experiment_spec.md) 的第 2 阶段建立四进口场景。每侧有 3 条驶入车道（左转、直行、右转各一条）和 2 条驶离车道。`scenario/intersection.sumocfg` 是可独立打开的短时演示场景，包含 12 辆测试车，覆盖四进口的全部转向。它不是正式的五阶段研究车流。

项目内的 `.tools/sumo/linux` 存放 SUMO 1.28.0 的 Ubuntu x86_64 安装包，不是 SUMO C++ 源代码。脚本通过 `sumo_runtime.py` 查找当前 Python 环境中的 SUMO；`.tools` 被 `.gitignore` 排除。Ubuntu 安装和验收见 [`docs/ubuntu_setup.md`](docs/ubuntu_setup.md)。

## 建网与运行

安装步骤见 [Ubuntu 部署说明](docs/ubuntu_setup.md)。安装完成后，在项目目录运行：

```bash
python scripts/build_intersection.py
python scripts/check_intersection.py
python scripts/run_adaptive_smoke.py
```

脚本会自动寻找当前平台的 SUMO；也可设置 `SUMO_HOME` 或传入 `sumo`、`netconvert` 可执行文件路径。`build_intersection.py` 从 `config/experiment.json` 生成全部 plain XML 和测试车辆，先调用 `netconvert` 取得实际信号连接编号，再据此生成灯色表并重新编译为 `intersection.net.xml`。检查过程的中间文件放在系统临时目录，不留在场景目录。不应直接修改生成的 XML；修改配置或建网脚本后重新生成。

## 场景约束

- `E_in` 是从东侧向西驶入路口的车流；`E_out` 是向东驶离路口。其他方位同理。
- 配置中的 200 m 是外围节点到路口中心的几何距离。SUMO 1.28.0 编译后，实际进口车道长约 186.4 m，足够容纳停车线上游 150 m 检测区，剩余约 36.4 m。
- SUMO 车道索引从右侧开始：进口 `0=右转`、`1=直行`、`2=左转`。每种转向只有一条对应连接。
- 四个绿灯组按东西直行/右转、东西左转、南北直行/右转、南北左转循环。每组之后有 3 s 黄灯、1 s 全红。固定绿灯为 25、10、20、10 s，一轮 81 s。
- 建网脚本会根据实际编译结果生成 `scenario/signal_links.json`。SUMO 的连接编号由 `netconvert` 排定，与源文件中车道排列可能不同；信号灯色据此映射，避免放错车道。
- `scripts/signal_controller.py` 是供后续感应与强化学习控制调用的安全约束：绿灯至少 10 s、最多 60 s；请求切换仍必须经过黄灯和全红。独立演示场景采用静态固定周期，因此 `min_green_s` 和 `max_green_s` **不属于 SUMO 静态信号程序的自动约束**，须由后续 TraCI 控制器调用该安全执行器。
- 本阶段仅模拟机动车，不含行人和自行车；右转随本方向直行组受控放行。

`check_intersection.py` 核对 8 条道路边、12 条转向连接、12 个信号状态、81 s 周期、安全执行器状态转换和 12 条测试路线的完成情况。`run_adaptive_smoke.py` 用 TraCI 在真实 SUMO 仿真中核对最短/最长绿灯及黄灯、全红过渡。已在 SUMO 1.28.0 下运行通过：12 辆测试车全部到达，运行结束时没有滞留车辆；启用路口碰撞检查后未报告碰撞。该短时烟雾测试不能替代后续高峰容量实验。

## 生成五阶段时变车流

正式车流由 `scripts/generate_demand.py` 生成。它按配置中的五个 900 s 阶段工作，每 60 s 为四个进口分别加入 `U(-0.15, 0.15)` 流量波动，再对左转/直行/右转比例加入 ±3 个百分点扰动并归一化，最后按 Poisson 过程抽取车辆到达时刻。示例：

```bash
python scripts/generate_demand.py --seed 0
```

文件写入 `results/demand/seed_0000/`：

- `demand.rou.xml`：可直接作为 SUMO `route-files` 的车辆清单；
- `demand_minute.csv`：每分钟、每进口的计划流量、比例和实际车辆数；
- `demand_curve.csv` / `demand_curve.svg`：配置流量、扰动后的计划流量和 Poisson 实现流量曲线；
- `metadata.json`：种子、车辆数、进口/转向汇总、阶段汇总和 route 文件哈希。

同一个 `--seed` 会逐字节生成相同的 route 文件；不同种子会产生不同的到达清单。生成器不覆盖现有结果目录，建议每个需求种子使用独立目录。批量生成训练、验证或测试数据时，分别使用配置中的种子区间，并在模型比较中复用同一需求文件。

```bash
python scripts/check_demand.py --seed 0
```

该检查会验证同一种子可复现、不同种子有差异、进口比例没有方向或缩放错误、阶段和转向比例归一化。Poisson 抽样和分钟扰动会使单个种子的实际比例围绕配置值波动；`metadata.json` 中的实际值是实验记录，应与 route 文件一起保存。

## TraCI 轨迹感知与定时控制指标

```bash
python scripts/run_fixed_trajectory.py --seed 0
python scripts/check_trajectory.py --seed 0
```

脚本每秒读取停车线上游 150 m 内的车辆轨迹，按 15 m 区段统计 12 条进口车道的车辆数和平均速度，同时统计每车道车辆数、排队数、平均速度和连续停止时长之和，并输出固定顺序的 293 维状态。逐车轨迹、逐秒/逐分钟指标和五阶段定时控制结果写入 `results/trajectory/seed_0000/fixed_time/`。字段与统计口径见 [`docs/trajectory_observation.md`](docs/trajectory_observation.md)。

## 传统控制基线

```bash
python scripts/run_baseline.py --controller fixed_time --seed 0
python scripts/run_baseline.py --controller actuated --seed 0
python scripts/check_baselines.py --seed 0
```

`fixed_time` 使用 25、10、20、10 s 固定绿灯；`actuated` 使用 5 s 决策间隔、50 m 检测范围、3 s 无新到达间隔。两者共用同一安全相位执行器和指标输出。参数验证及结果见 [`docs/baseline_controllers.md`](docs/baseline_controllers.md)。

## 强化学习环境

```bash
python scripts/run_random_rl.py --seed 0 --policy-seed 0
python scripts/check_rl_environment.py
```

`TrafficSignalEnv` 提供 `reset(seed)`、`step(action)` 和 `close()`，返回 293 维轨迹状态及区间奖励；`0` 表示保持绿灯，`1` 表示请求下一相位。黄灯、全红和最短/最长绿灯由安全执行器统一处理。接口和终止条件见 [`docs/rl_environment.md`](docs/rl_environment.md)。

## DQN 训练

训练、验证集选模、检查点保存与恢复见 [`docs/dqn_training.md`](docs/dqn_training.md)。先运行 `python scripts/check_dqn.py`，再按文档执行短试训。训练结果默认保存在 `results/dqn/model_seed_<seed>/`。

30 m 近端状态消融的实现与服务器运行步骤见 [`docs/ablation_30m.md`](docs/ablation_30m.md)。它使用相同训练预算，输出到独立目录，不覆盖完整 150 m 模型。

训练完成后的独立测试与配对比较见 [`docs/test_evaluation.md`](docs/test_evaluation.md)。

学术风格结果图和阶段统计见 [`docs/plot_results.md`](docs/plot_results.md)。

## 课程作业发布与复现

这个仓库只保存源代码、配置、路网、论文源文件和说明文档。SUMO 安装包、仿真输出、训练 checkpoint 和临时图被 `.gitignore` 排除，避免把大文件和机器相关路径提交到 GitHub。

在 Ubuntu 22.04、Python 3.10 环境中，先按 [`docs/ubuntu_setup.md`](docs/ubuntu_setup.md) 安装 SUMO，再执行：

```bash
python scripts/check_ubuntu.py
python scripts/build_intersection.py
python scripts/check_intersection.py
python scripts/generate_demand.py --seed 0
python scripts/check_demand.py --seed 0
python scripts/run_baseline.py --controller fixed_time --seed 0
python scripts/run_baseline.py --controller actuated --seed 0
python scripts/check_baselines.py --seed 0
python scripts/check_dqn.py
```

正式训练和测试需要较多时间与磁盘空间，命令和参数见 `docs/dqn_training.md`、`docs/test_evaluation.md`，不把已有服务器结果当作仓库输入。课程作业提交时，建议同时附上运行环境、Git commit、验收命令输出和结果图；不要提交访问令牌、密码或个人服务器路径。

## 代码范围与限制

这是一个用于课程作业和方法验证的 SUMO 单点交叉口研究原型，不是生产级交通控制系统。车辆需求、路网、控制器和评价脚本均用于可复现实验；结果解释应以独立测试需求种子和文档规定的统计口径为准。图示场景使用固定时间信号，仅用于展示路网结构。

## 引用与致谢

本项目使用 [Eclipse SUMO](https://eclipse.dev/sumo/) 进行交通仿真，使用 PyTorch 实现 DQN。请遵守各自许可证和引用要求；课程提交时可在报告中注明 SUMO 版本、Python 版本、PyTorch 版本和 Git commit。
