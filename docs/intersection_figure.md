# SUMO 十字路口论文图

`scripts/render_intersection_figure.py` 在服务器用真实 `sumo-gui` 打开项目的四进口路网与测试种子 2000 的车流，在仿真约 1950 s 截图，并排成简洁的论文图。图示的是路网、车道和车辆，不是 DQN 的控制效果图。画面使用路网自带的定时信号程序展示车辆，实验比较仍以独立测试结果为准。

在 Ubuntu 无桌面的服务器上，先确认 Conda 环境里已经安装项目自带的 SUMO 1.28.0 wheel。`sumo-gui` 需要虚拟显示器；如未安装 `xvfb-run`，使用下面的系统命令安装：

```bash
apt-get update
apt-get install -y xvfb xauth
```

然后在项目目录执行：

```bash
cd /root/autodl-tmp/SUMO-ubuntu
conda activate /root/autodl-tmp/conda-sumo-rl
python -c "import sumo; from pathlib import Path; print(Path(sumo.__file__).parent / 'bin' / 'sumo-gui')"
test -f results/demand/seed_2000/demand.sumocfg || python scripts/generate_demand.py --seed 2000
xvfb-run -a -s '-screen 0 1600x1600x24' \
  python scripts/render_intersection_figure.py \
  --sumocfg results/demand/seed_2000/demand.sumocfg \
  --snapshot-time 1950 \
  --output-dir results/figures
```

`sumo-gui --version` 只确认程序和图形库能启动，不能确认它加载路网后可接受 TraCI 连接。若截图命令出现 `Retrying in 1 seconds`，说明正在等待 GUI 的 TraCI 端口，尚未进入截图时刻。GUI 也可能已经打开端口但尚未回复 TraCI 握手；当前脚本为整个启动过程设置了 30 秒超时，并将 GUI 日志写到 `results/figures/intersection_sumo_gui.log`。若超时，请将完整输出与该日志发回分析。

输出：

- `results/figures/intersection_sumo_gui_raw.png`：SUMO GUI 原始 2400 × 2400 截图，供检查路口实际画面；
- `results/figures/fig8_sumo_intersection_seed_2000.png`、`.pdf`、`.svg`：论文与汇报用排版图；
- `results/figures/fig8_sumo_intersection_metadata.json`：截图时间、相位、车辆数及原始截图哈希。

可在 Overleaf 上传 PDF，插入：

```latex
\begin{figure}[htbp]
  \centering
  \includegraphics[width=\linewidth]{fig8_sumo_intersection_seed_2000.pdf}
  \caption{四进口单点交叉口的SUMO可视化场景。每个进口设置左转、直行、右转三条专用车道；画面为定时信号程序下的场景快照，仅用于展示路网结构。}
  \label{fig:sumo-intersection}
\end{figure}
```

服务器首次运行若提示缺少 X11/FOX 系统库，请贴出 `sumo-gui` 的完整报错；不要改动路网或训练数据来规避显示依赖。本文图像脚本只读取现有需求和路网，不修改仿真配置、模型或测试结果。
