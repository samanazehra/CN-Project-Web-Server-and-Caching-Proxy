"""
record_demo.py - records the live demo with voiceover and captions.

    pip install imageio-ffmpeg
    python scripts/narration.py        (once: generates the voice clips)
    python scripts/record_demo.py      -> demo_video.mp4 in the project root

Steps: 1) record the desktop with ffmpeg while scripts/demo_scenes.ps1 runs the demo
in a maximized window, logging when each scene starts; 2) place each scene's voice clip
at that moment; 3) burn the narration in as captions. Don't touch the mouse/keyboard
while it records (about 3 minutes).
"""
import json
import os
import re
import subprocess
import time

import imageio_ffmpeg

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUILD = os.path.join(ROOT, "video_build")
RAW = os.path.join(BUILD, "demo_raw.mp4")
OUT = os.path.join(ROOT, "demo_video.mp4")
SCENE_LOG = os.path.join(BUILD, "scene_times.csv")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
CAPTION_STYLE = ("FontName=Segoe UI,FontSize=14,PrimaryColour=&H00FFFFFF,BorderStyle=3,"
                 "BackColour=&H99000000,OutlineColour=&H99000000,Outline=4,Shadow=0,MarginV=14")


def maximized():
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 3  # SW_MAXIMIZE
    return si


def record():
    if os.path.exists(SCENE_LOG):
        os.remove(SCENE_LOG)
    rec = subprocess.Popen(
        [FFMPEG, "-y", "-f", "gdigrab", "-framerate", "15", "-draw_mouse", "0", "-i", "desktop",
         "-vf", "scale=1920:-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
         "-pix_fmt", "yuv420p", RAW],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rec_start = time.time() + 0.5  # gdigrab needs ~0.5 s before the first frame
    time.sleep(2)
    demo = subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         os.path.join(ROOT, "scripts", "demo_scenes.ps1"), "-SceneLog", SCENE_LOG],
        creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=maximized())
    demo.wait()
    time.sleep(1)
    rec.communicate(b"q", timeout=60)
    return rec_start


def srt_time(t):
    ms = int(round(t * 1000))
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def chunks(text, max_chars=95):
    """Split a caption into subtitle lines of at most ~max_chars, at sentence/word boundaries."""
    out = []
    for sentence in re.split(r"(?<=[.:])\s+", text):
        line = ""
        for word in sentence.split():
            if line and len(line) + 1 + len(word) > max_chars:
                out.append(line)
                line = word
            else:
                line = (line + " " + word).strip()
        if line:
            out.append(line)
    return out


def build(rec_start):
    with open(os.path.join(BUILD, "durations.json")) as f:
        durations = json.load(f)
    with open(os.path.join(BUILD, "captions.json"), encoding="utf-8") as f:
        captions = json.load(f)
    starts = {}
    with open(SCENE_LOG) as f:
        for line in f:
            sid, epoch = line.strip().split(",")
            starts[sid] = float(epoch) - rec_start + 0.3

    # Captions: each scene's narration split into lines, timed by length.
    srt, n = [], 1
    for sid in sorted(starts):
        parts = chunks(captions[sid])
        total_chars = sum(len(p) for p in parts)
        t = starts[sid]
        for p in parts:
            d = durations[sid] * len(p) / total_chars
            srt.append("%d\n%s --> %s\n%s\n" % (n, srt_time(t), srt_time(t + d), p))
            n += 1
            t += d
    with open(os.path.join(BUILD, "captions.srt"), "w", encoding="utf-8") as f:
        f.write("\n".join(srt))

    # Voiceover: every clip delayed to its scene's start, then mixed into one track.
    ids = sorted(starts)
    args = [FFMPEG, "-y", "-i", RAW]
    for sid in ids:
        args += ["-i", os.path.join(BUILD, "scene_%s.wav" % sid)]
    filters = ["[%d:a]adelay=%d|%d[a%d]" % (i + 1, starts[s] * 1000, starts[s] * 1000, i + 1)
               for i, s in enumerate(ids)]
    filters.append("".join("[a%d]" % (i + 1) for i in range(len(ids))) +
                   "amix=inputs=%d:normalize=0,volume=1.6[aout]" % len(ids))
    filters.append("[0:v]subtitles=captions.srt:force_style='%s'[vout]" % CAPTION_STYLE)
    args += ["-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "128k", "-shortest", OUT]
    # Run inside video_build so the subtitles filter gets a plain relative file name.
    subprocess.run(args, cwd=BUILD, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    os.makedirs(BUILD, exist_ok=True)
    if not os.path.exists(os.path.join(BUILD, "durations.json")):
        raise SystemExit("Run python scripts/narration.py first.")
    rec_start = record()
    with open(os.path.join(BUILD, "rec_start.txt"), "w") as f:
        f.write(str(rec_start))
    build(rec_start)
    print("saved %s (%.1f MB)" % (OUT, os.path.getsize(OUT) / 1e6))


if __name__ == "__main__":
    main()
