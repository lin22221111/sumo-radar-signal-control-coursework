# Ubuntu 22.04 服务器部署

项目优先使用 `SUMO_HOME/bin`，其次使用当前 Python 环境中安装的 `eclipse-sumo`。

## 安装

在 AutoDL 服务器运行 `df -h`，确认数据盘挂载路径，通常为 `/root/autodl-tmp`。当前镜像的 Python 3.10 符合代码要求；建议新建独立环境，避免与基础环境中的包相互影响。若项目当前在 `/root/SUMO`，可先确认目标目录不存在，再移到数据盘：

```bash
test ! -e /root/autodl-tmp/SUMO
mv /root/SUMO /root/autodl-tmp/SUMO
cd /root/autodl-tmp/SUMO
conda create -p /root/autodl-tmp/SUMO/.conda python=3.10 -y
conda activate /root/autodl-tmp/SUMO/.conda
bash scripts/install_sumo_ubuntu.sh
```

安装脚本优先使用项目 `.tools/sumo/linux` 中的两个官方 PyPI wheel，安装前校验 SHA-256；若未复制 wheel，则从 PyPI 安装 `eclipse-sumo==1.28.0` 和 `sumo-data==1.28.0`。Linux wheel 内含 `sumo`、`netconvert` 和 TraCI 工具。

| 文件 | SHA-256 |
| --- | --- |
| `eclipse_sumo-1.28.0-py3-none-manylinux_2_28_x86_64.whl` | `ec7042794e5ab1d806b90a5983aeda4a978dc4224141b94c0ff3affeeb4ec977` |
| `sumo_data-1.28.0-py3-none-any.whl` | `1f934259d328ed42d12ae0852bae654c79457debbf68b51406aa817c2088b037` |

## 服务器验收

```bash
python scripts/check_ubuntu.py
python scripts/build_intersection.py
python scripts/check_intersection.py
python scripts/run_adaptive_smoke.py
python scripts/generate_demand.py --seed 0
python scripts/check_demand.py --seed 0
python scripts/run_baseline.py --controller fixed_time --seed 0
python scripts/run_baseline.py --controller actuated --seed 0
python scripts/check_baselines.py --seed 0
python scripts/run_random_rl.py --seed 0 --policy-seed 0
python scripts/check_rl_environment.py
```

这些命令在服务器上重新编译路网、生成 POSIX 路径的需求配置，并验证传统控制和 RL 环境。上传代码后须在服务器上重新运行需求生成器。项目代码、wheel、结果和后续训练检查点建议放在数据盘。

Linux wheel 已下载并校验；Ubuntu 运行验收需在服务器上执行上述命令后才能确认。
