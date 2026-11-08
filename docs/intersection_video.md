# SUMO 十字路口视频

`scripts/render_intersection_video.py` 使用服务器上真正的 `sumo-gui` 逐帧截图，生成 20 s 的 1600 × 900 MP4。默认从测试需求 seed 2000 的 1800 s 开始，覆盖 200 s 仿真，以 20 fps 和 10 倍速播放。画面左侧保留路口原貌，右侧显示仿真时间、实时信号相位和路网内车辆数。浅色排版不修改路网、车辆路线或实验结果。该视频使用路网自带的定时信号程序，只用于展示仿真场景，不能作为 DQN 控制效果的证据。

在服务器执行：

```bash
cd /root/autodl-tmp/SUMO-ubuntu
conda activate /root/autodl-tmp/conda-sumo-rl
python -c 'import PIL; print(PIL.__version__)'
ffmpeg -version
test -f results/demand/seed_2000/demand.sumocfg || python scripts/generate_demand.py --seed 2000
xvfb-run -a -s '-screen 0 1600x1600x24' \
  python scripts/render_intersection_video.py \
  --sumocfg results/demand/seed_2000/demand.sumocfg \
  --output-dir results/figures
```

若缺少依赖，在环境中执行 `python -m pip install Pillow`，系统中执行 `apt-get update && apt-get install -y ffmpeg xvfb xauth`。输出为 `results/figures/sumo_intersection_seed_2000_20s.mp4`、`results/figures/sumo_intersection_video_preview.png` 与 `results/figures/sumo_intersection_video_metadata.json`。预览图是第一帧，便于先检查真实 GUI 路网画面。视频编码在所有帧录制完后开始；录制时每 100 帧打印一次进度。默认 400 帧，在服务器虚拟显示和软件渲染下可能需要数分钟。请等待最终 `PASS`，不要在进度刚到仿真 1800 s 时按 `Ctrl+C`。

验收命令：

```bash
ffprobe -v error -select_streams v:0 \
  -show_entries stream=width,height,r_frame_rate,nb_frames \
  -show_entries format=duration \
  -of default=noprint_wrappers=1 \
  results/figures/sumo_intersection_seed_2000_20s.mp4
```

预期为 1600 × 900、20 fps、400 帧、约 20 s。请观看实际视频，确认路口位于画面中央，车辆与相位可见。若画面黑屏或视角不合适，请提供任意一帧实际截图以便调整。
