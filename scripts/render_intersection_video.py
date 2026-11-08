"""Record a 20-second research scene from real SUMO GUI screenshots.

The default 200 simulation seconds are played at 20 frames per second, so
the finished video is 20 seconds long at 10x simulation time. It illustrates
the network with its built-in fixed-time plan, not a trained controller.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from sumo_runtime import binary, environment, load_traci


ROOT = Path(__file__).resolve().parents[1]
VIEW = "View #0"
PHASES = ("E-W  THROUGH + RIGHT", "E-W  LEFT",
          "N-S  THROUGH + RIGHT", "N-S  LEFT")
INK = "#193840"
MUTED = "#677E84"
TEAL = "#138D93"
CORAL = "#DE795D"
BG = "#F7FAF9"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    suffix = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    candidates = (Path("/usr/share/fonts/truetype/dejavu") / suffix,
                  Path("/usr/share/fonts/truetype/liberation2") /
                  ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"),
                  Path("C:/Windows/Fonts") / ("arialbd.ttf" if bold else "arial.ttf"))
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def label(draw: ImageDraw.ImageDraw, xy: tuple[int, int], value: str,
          size: int, color: str = INK, bold: bool = False) -> None:
    draw.text(xy, value, fill=color, font=font(size, bold))


def compose_frame(raw: Path, destination: Path, simulation_time: float,
                  phase_index: int, vehicle_count: int,
                  start_time: int, sim_duration: float) -> None:
    with Image.open(raw) as source:
        scene = source.convert("RGB")
    canvas = Image.new("RGB", (1600, 900), BG)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((38, 39, 1562, 861), radius=24,
                           fill="#FFFFFF", outline="#DCE8E7", width=2)
    scene.thumbnail((795, 795), Image.Resampling.LANCZOS)
    scene_box = (56, 54, 867, 846)
    draw.rounded_rectangle(scene_box, radius=16, fill="#EFF4F3")
    canvas.paste(scene, (64 + (795 - scene.width) // 2,
                         54 + (792 - scene.height) // 2))
    draw.line((900, 66, 900, 833), fill="#DFE9E8", width=2)

    x = 940
    label(draw, (x, 91), "SUMO  /  INTERSECTION STUDY", 19, TEAL, True)
    label(draw, (x, 147), "Four-approach", 42, INK, True)
    label(draw, (x, 204), "signalized junction", 42, INK, True)
    draw.line((x, 285, 1515, 285), fill="#DCE8E7", width=2)

    label(draw, (x, 332), "SIMULATION TIME", 17, MUTED, True)
    label(draw, (x, 365), f"{simulation_time:,.1f} s", 48, INK, True)
    label(draw, (x, 447), "ACTIVE SIGNAL", 17, MUTED, True)
    group = PHASES[min(phase_index // 3, len(PHASES) - 1)]
    state = ("GREEN", "YELLOW", "ALL RED")[phase_index % 3]
    signal_color = TEAL if state == "GREEN" else CORAL if state == "YELLOW" else MUTED
    draw.rounded_rectangle((x, 483, 1518, 553), radius=12, fill="#ECF5F4")
    label(draw, (x + 20, 496), group, 21, INK, True)
    label(draw, (x + 20, 560), state, 18, signal_color, True)

    label(draw, (x, 642), "VEHICLES IN NETWORK", 17, MUTED, True)
    label(draw, (x, 676), f"{vehicle_count:02d}", 44, INK, True)
    draw.line((x, 769, 1518, 769), fill="#DCE8E7", width=2)
    label(draw, (x, 791), "12 inbound lanes  /  150 m observation range", 16, MUTED)
    label(draw, (x, 816), "Fixed-time scene  |  illustrative visualization", 14, MUTED)

    progress = max(0, min(1, (simulation_time - start_time) / sim_duration))
    draw.rounded_rectangle((58, 833, 867, 843), radius=5, fill="#E1ECEB")
    draw.rounded_rectangle((58, 833, 58 + max(10, int(809 * progress)), 843),
                           radius=5, fill=TEAL)
    canvas.save(destination, format="PNG", optimize=False)


def run(args: argparse.Namespace) -> dict:
    traci = load_traci()
    os.environ.update(environment())
    os.environ.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise FileNotFoundError("ffmpeg is required. Install it with: apt-get install -y ffmpeg")
    gui_log = args.output_dir / "intersection_video_sumo_gui.log"
    # Render at each simulation instant; TraCI screenshots are written on the
    # next step, so the displayed time and phase belong to that next instant.
    step_length = args.sim_seconds_per_frame
    command = [binary("sumo-gui"), "-c", str(args.sumocfg.resolve()),
               "--no-step-log", "true", "--start", "true",
               "--window-size", "1200,1200", "--seed", "2000",
               "--step-length", str(step_length),
               "--log", str(gui_log.resolve())]
    output = args.output_dir / "sumo_intersection_seed_2000_20s.mp4"
    frame_count = args.duration_s * args.fps
    sim_duration = frame_count * args.sim_seconds_per_frame
    started = False
    with tempfile.TemporaryDirectory(prefix="sumo-video-frames-") as temp:
        frames = Path(temp)
        raw = frames / "raw.png"
        try:
            print(f"Starting SUMO GUI: {' '.join(command)}", flush=True)

            def on_startup_timeout(_signum, _frame):
                raise TimeoutError(f"SUMO GUI did not answer within 30 s; check {gui_log}")

            previous_handler = signal.signal(signal.SIGALRM, on_startup_timeout)
            signal.alarm(30)
            try:
                traci.start(command, numRetries=10, verbose=True, stdout=sys.stdout)
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, previous_handler)
            started = True
            if not traci.gui.hasView(VIEW):
                raise RuntimeError(f"SUMO GUI view {VIEW!r} is unavailable")
            traci.gui.setSchema(VIEW, "real world")
            traci.gui.setBoundary(VIEW, 42, 42, 358, 358)
            traci.gui.setAngle(VIEW, 0)
            traci.simulationStep(args.start_time_s)
            print(f"Pre-roll reached {traci.simulation.getTime():.0f} s; recording {frame_count} frames", flush=True)

            for index in range(frame_count):
                traci.gui.screenshot(VIEW, str(raw.resolve()), 1000, 1000)
                traci.simulationStep()
                phase_index = int(traci.trafficlight.getPhase("J"))
                vehicle_count = len(traci.vehicle.getIDList())
                if not raw.is_file() or raw.stat().st_size < 1000:
                    raise RuntimeError(f"SUMO GUI did not write frame {index + 1}: {raw}")
                compose_frame(raw, frames / f"frame_{index:05d}.png",
                              traci.simulation.getTime(), phase_index,
                              vehicle_count, args.start_time_s, sim_duration)
                if index == 0:
                    shutil.copyfile(frames / "frame_00000.png",
                                    args.output_dir / "sumo_intersection_video_preview.png")
                if (index + 1) % (args.fps * 5) == 0:
                    print(f"Recorded {index + 1}/{frame_count} frames", flush=True)
        finally:
            if started:
                try:
                    traci.close(wait=False)
                except Exception as error:
                    print(f"Warning: GUI close failed: {error}", file=sys.stderr, flush=True)

        encode = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                  "-framerate", str(args.fps), "-i", str(frames / "frame_%05d.png"),
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                  "-movflags", "+faststart", str(output)]
        print("Encoding MP4", flush=True)
        subprocess.run(encode, check=True)

    if not output.is_file() or output.stat().st_size < 10000:
        raise RuntimeError(f"Video encoding failed: {output}")
    metadata = {"status": "PASS", "video": str(output),
                "duration_s": args.duration_s, "fps": args.fps,
                "frame_count": frame_count,
                "simulation_start_s": args.start_time_s,
                "simulation_end_s": args.start_time_s + sim_duration,
                "playback_speed": f"{args.fps * args.sim_seconds_per_frame:g}x",
                "scene_control": "network fixed-time program",
                "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}
    (args.output_dir / "sumo_intersection_video_metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sumocfg", type=Path,
                        default=ROOT / "results/demand/seed_2000/demand.sumocfg")
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "results/figures")
    parser.add_argument("--start-time-s", type=int, default=1800)
    parser.add_argument("--duration-s", type=int, default=20)
    parser.add_argument("--fps", type=int, default=20)
    parser.add_argument("--sim-seconds-per-frame", type=float, default=0.5)
    args = parser.parse_args()
    if not args.sumocfg.is_file():
        parser.error(f"SUMO config not found: {args.sumocfg}")
    root = ET.parse(args.sumocfg).getroot()
    net = root.find("./input/net-file")
    if net is None or not (args.sumocfg.parent / net.get("value", "")).resolve().is_file():
        parser.error(f"SUMO network path is invalid: {args.sumocfg}")
    if args.start_time_s < 0 or args.duration_s < 1 or args.fps < 1 or args.sim_seconds_per_frame <= 0:
        parser.error("start time must be nonnegative; duration, fps and simulation stride must be positive")
    end_setting = root.find("./time/end")
    if end_setting is not None:
        simulation_end = float(end_setting.get("value", "0"))
        if args.start_time_s + args.duration_s * args.fps * args.sim_seconds_per_frame >= simulation_end:
            parser.error(f"recording must finish before simulation end ({simulation_end:g} s)")
    print(json.dumps(run(args), indent=2), flush=True)


if __name__ == "__main__":
    main()
