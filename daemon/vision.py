import math
import re
import subprocess
from pathlib import Path

PPM_HEADER = re.compile(rb"P6\s+(\d+)\s+(\d+)\s+\d+\s")
PIXEL_NOISE = 12
MIN_SAMPLE_SECONDS = 2
MIN_SCENE_GAP_SECONDS = 1
SCENE_THRESHOLD = 0.3
KEYFRAME_WIDTH = 320
GRID_COLUMNS = 4
GRID_FRAMES = 12
SHOWINFO_TIME = re.compile(r"Parsed_showinfo.*?pts_time:\s*([\d.]+)")
DOWNLOAD_FORMAT = "bv*[height<=480]/b[height<=480]/worst"


def _pixels(ppm):
    header = PPM_HEADER.match(ppm)
    return (int(header.group(1)), int(header.group(2))), ppm[header.end():]


def change_ratio(before, after, ignore=None):
    size, old = _pixels(before)
    new_size, new = _pixels(after)
    if size != new_size:
        return 1
    width, height = size
    x0, y0, x1, y1 = ignore or (0, 0, 0, 0)
    changed = 0
    for y in range(height):
        for x in range(width):
            if x0 <= x < x1 and y0 <= y < y1:
                continue
            i = (y * width + x) * 3
            if max(abs(old[i] - new[i]), abs(old[i + 1] - new[i + 1]), abs(old[i + 2] - new[i + 2])) > PIXEL_NOISE:
                changed += 1
    return changed / (width * height)


def _label_font():
    return subprocess.run(["fc-match", "-f", "%{file}", "sans-serif"], capture_output=True, text=True, check=True).stdout


def tile(frames, columns):
    command = ["magick", "montage", "-font", _label_font()]
    for label, path in frames:
        command += ["-label", label, str(path)]
    command += ["-tile", f"{columns}x", "-geometry", "+4+4", "-background", "#111111", "-fill", "white", "-pointsize", "16", "-quality", "75", "jpeg:-"]
    return subprocess.run(command, capture_output=True, check=True).stdout


def sample_interval(duration, max_frames):
    return max(MIN_SAMPLE_SECONDS, math.ceil(duration / max_frames))


def _duration(path):
    output = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(output.strip())


def _download(url, workdir):
    subprocess.run(
        ["yt-dlp", "--no-playlist", "-f", DOWNLOAD_FORMAT, "-o", str(workdir / "video.%(ext)s"), url],
        capture_output=True, check=True, timeout=300,
    )
    return next(workdir.glob("video.*"))


def video_keyframes(source, workdir, start=0, end=None, max_frames=24):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    video = _download(source, workdir) if source.startswith(("http://", "https://")) else Path(source).expanduser()
    length = (end if end is not None else _duration(video)) - start
    interval = sample_interval(length, max_frames)
    select = (
        f"isnan(prev_selected_t)+gte(t-prev_selected_t\\,{interval})"
        f"+gt(scene\\,{SCENE_THRESHOLD})*gte(t-prev_selected_t\\,{MIN_SCENE_GAP_SECONDS})"
    )
    filters = f"select='{select}',scale={KEYFRAME_WIDTH}:-2,showinfo"
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(video),
         "-vf", filters, "-fps_mode", "vfr", "-frames:v", str(max_frames), "-q:v", "4", str(workdir / "frame_%03d.jpg")],
        capture_output=True, text=True, check=True, timeout=300,
    )
    times = [start + float(seconds) for seconds in SHOWINFO_TIME.findall(result.stderr)]
    frames = sorted(workdir.glob("frame_*.jpg"))
    labelled = [(_clock(time), frame) for time, frame in zip(times, frames)]
    return [tile(labelled[i:i + GRID_FRAMES], GRID_COLUMNS) for i in range(0, len(labelled), GRID_FRAMES)]


def _clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02d}"
