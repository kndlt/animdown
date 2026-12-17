#!/usr/bin/env python3
"""Write a finished film down as Animdown: one shot per detected cut, its middle frame as the shot's image, and the
film's soundtrack as one sound clip that plays to the end.

    python tools/from_video.py FILM.mp4 OUTDIR [--threshold 0.3] [--min-frames 4] [--width 960] [--title TITLE]

Needs ffmpeg and ffprobe; standard library only. Writes OUTDIR/<name>.ad, OUTDIR/frames/<shot>.jpg and
OUTDIR/sound/<name>.<ext> (the soundtrack, copied without re-encoding when its codec allows). The per-frame scene
scores are kept in OUTDIR/scenes.tsv, so a second run with another --threshold doesn't decode the film again.

A cut is a frame whose scene score (ffmpeg's `scene`, 0 to 1: how different it is from the frame before) is at
least --threshold, or where the picture goes to black or comes back (fades through black, which the scene score
misses; black is nothing brighter than --black), and at least --min-frames after the previous cut. Dissolves and
fast motion fool it: a dissolve is usually missed or split, and a whip pan, a flash or a figure crossing close to
the camera can make a cut that isn't one. Everything it writes is marked `reviewed: false` (SPEC 8).

    python tools/from_video.py FILM.mp4 OUTDIR [--black 40] [--name NAME]

A film at 23.976 or 29.97 keeps its exact rate as a ratio (`fps: "24000/1001"`, SPEC 4.1), and the film's
background is black, as video's is (SPEC 4.2); the file lists the features it uses in `requires`.
"""
import argparse
import json
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

AUDIO_EXT = {"vorbis": ".ogg", "opus": ".ogg", "flac": ".flac", "aac": ".m4a", "alac": ".m4a", "mp3": ".mp3",
             "pcm_s16le": ".wav", "pcm_s24le": ".wav", "pcm_f32le": ".wav"}


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True)


def probe(film):
    out = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(film)).stdout)
    video = next(s for s in out["streams"] if s["codec_type"] == "video")
    audio = next((s for s in out["streams"] if s["codec_type"] == "audio"), None)
    # ffprobe's two rates disagree on some files (r 1199/50 with avg 24000/1001; r 24 with avg 24.0003): take the
    # one that is a rate films use, a whole number or NTSC's n*1000/1001
    rates = [Fraction(video[k]) for k in ("r_frame_rate", "avg_frame_rate") if video.get(k, "0/0") != "0/0"]
    rate = next((r for r in rates if r.denominator in (1, 1001)), rates[0])
    if any(abs(r - rate) / rate > 0.001 for r in rates):
        print(f"warning: frame rates {[str(r) for r in rates]}: the film may be variable frame rate, and its cuts "
              "may land off by a frame", file=sys.stderr)
    w, h = int(video["width"]), int(video["height"])
    sar = Fraction(video.get("sample_aspect_ratio", "1:1").replace(":", "/")) if video.get("sample_aspect_ratio",
                                                                                         "0:1") != "0:1" else 1
    if sar != 1:                          # anamorphic: Animdown's size is the picture as shown
        w = w * sar
    # even sizes: H.264 in 4:2:0, what renderers write, can't encode an odd width or height (BBB's 640x359)
    w, h = round(w / 2) * 2, round(h / 2) * 2
    return dict(rate=rate, size=(w, h), audio=audio, vstart=float(video.get("start_time", 0)),
                astart=float(audio.get("start_time", 0)) if audio else 0.0)


def scene_scores(film, cache):
    """Per frame, in order: (scene score, brightest luma 0-255), from ffmpeg's scene and signalstats filters.
    Cached in scenes.tsv."""
    if cache.exists():
        return [tuple(map(float, line.split("\t")[1:3])) for line in cache.read_text().splitlines()]
    print("detecting cuts (decodes the whole film once)...", file=sys.stderr)
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(film), "-an", "-sn", "-vf",
                        "scale=320:-2,signalstats,select='gte(scene,0)',metadata=print:file=-",
                        "-fps_mode", "passthrough", "-f", "null", "-"], check=True, capture_output=True, text=True)
    frames = []
    for line in p.stdout.splitlines():
        if line.startswith("frame:"):
            frames.append([0.0, 0.0])
        elif line.startswith("lavfi.scene_score=") and frames:
            frames[-1][0] = float(line.split("=", 1)[1])
        elif line.startswith("lavfi.signalstats.YMAX=") and frames:
            frames[-1][1] = float(line.split("=", 1)[1])
    cache.write_text("".join(f"{i}\t{s:.6f}\t{y:.2f}\n" for i, (s, y) in enumerate(frames)))
    return [tuple(f) for f in frames]


def cuts(frames, threshold, min_frames, black):
    """Frame numbers where shots start (the first is 0): a frame whose scene score is at least threshold, or where
    the picture goes to black or comes back from it (fades through black, which the scene score misses). Black is
    a frame with nothing bright in it, so a small drawing on a black ground is not black."""
    dark = [y <= black for _, y in frames]
    starts = [0]
    for i, (s, _) in enumerate(frames):
        if i and (s >= threshold or dark[i] != dark[i - 1]) and i - starts[-1] >= min_frames:
            starts.append(i)
    if len(frames) - starts[-1] < min_frames and len(starts) > 1:      # a sliver at the very end joins the last shot
        starts.pop()
    return starts


def grab_frames(film, picks, size, folder):
    """Save frame number picks[k] as folder/<k+1>.jpg, (w, h) pixels, in one decoding pass."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.jpg"):
        old.unlink()
    script = folder.parent / "select.txt"
    def either(ns):                       # a balanced sum: ffmpeg can't parse a flat chain of more than ~100 terms
        if len(ns) == 1:
            return f"eq(n\\,{ns[0]})"
        return f"({either(ns[:len(ns) // 2])}+{either(ns[len(ns) // 2:])})"
    script.write_text(f"select='{either(picks)}',scale={size[0]}:{size[1]},setsar=1")
    run("ffmpeg", "-v", "error", "-y", "-i", str(film), "-an", "-sn", "-/vf", str(script),
        "-fps_mode", "passthrough", "-q:v", "3", str(folder / "tmp_%05d.jpg"))
    script.unlink()
    got = sorted(folder.glob("tmp_*.jpg"))
    if len(got) != len(picks):
        raise SystemExit(f"expected {len(picks)} frames, ffmpeg wrote {len(got)}")
    for k, f in enumerate(got):
        f.rename(folder / f"{k + 1}.jpg")


def soundtrack(film, info, name, folder):
    """Copy the soundtrack out (no re-encoding when the codec allows) and measure its peak in dB."""
    a = info["audio"]
    folder.mkdir(parents=True, exist_ok=True)
    ext = AUDIO_EXT.get(a["codec_name"])
    out = folder / f"{name}{ext or '.flac'}"
    run("ffmpeg", "-v", "error", "-y", "-i", str(film), "-vn", "-sn", "-map", "0:a:0",
        *(["-c:a", "copy"] if ext else ["-c:a", "flac"]), str(out))
    err = run("ffmpeg", "-v", "info", "-i", str(out), "-af", "volumedetect", "-f", "null", "-").stderr
    peak = float(re.search(r"max_volume:\s*(-?[\d.]+) dB", err).group(1))
    return out.name, peak


def ad_string(s):
    return json.dumps(s, ensure_ascii=False)            # a JSON string is a YAML string


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("film", type=Path)
    ap.add_argument("outdir", type=Path)
    ap.add_argument("--threshold", type=float, default=0.3, help="scene score that makes a cut (0-1)")
    ap.add_argument("--min-frames", type=int, default=4, help="shortest shot, in frames")
    ap.add_argument("--black", type=float, default=40, help="a frame whose brightest luma (0-255) is at most this "
                    "is black")
    ap.add_argument("--width", type=int, default=960, help="width of the shot images, at most the film's")
    ap.add_argument("--title")
    ap.add_argument("--name", help="file name for the .ad (default: the film's)")
    a = ap.parse_args()

    name = a.name or re.sub(r"[^A-Za-z0-9_.-]+", "-", a.film.stem)
    a.outdir.mkdir(parents=True, exist_ok=True)
    info = probe(a.film)
    scores = scene_scores(a.film, a.outdir / "scenes.tsv")
    total = len(scores)
    starts = cuts(scores, a.threshold, a.min_frames, a.black)
    ends = starts[1:] + [total]
    # the images have the picture's shape exactly, so a renderer fits them edge to edge with no paper showing;
    # never wider than the film
    W, H = info["size"]
    fw = min(a.width, W)
    grab_frames(a.film, [(s + e - 1) // 2 for s, e in zip(starts, ends)], (fw, round(fw * H / W)), a.outdir / "frames")

    rate = Fraction(info["rate"])
    fps = str(rate.numerator) if rate.denominator == 1 else f'"{rate.numerator}/{rate.denominator}"'
    requires = (["fps-ratio"] if rate.denominator != 1 else []) + ["colors"]
    lines = ["animdown: 1", f"# Written by tools/from_video.py from {a.film.name}: {len(starts)} cuts at scene score "
             f">= {a.threshold} or into/out of black, at least {a.min_frames} frames apart; each image is the cut's middle frame.",
             f"title: {ad_string(a.title or a.film.stem)}", f"fps: {fps}"]
    lines += ["size: %dx%d" % info["size"], 'background: "#000000"', "sounds: sound", "cut-labels: false",
              f"requires: [{', '.join(requires)}]", "shots:"]

    sound = None
    if info["audio"]:
        file, peak = soundtrack(a.film, info, name, a.outdir / "sound")
        offset = round(info["astart"] - info["vstart"], 3)
        sound = (f"{{at: {offset:g}, file: {ad_string(file)}, level: {peak:g}, until: end, "
                 f"label: soundtrack, reviewed: false}}")
    for k, (s, e) in enumerate(zip(starts, ends)):
        lines += [f"  - shot: {k + 1}", f"    time: {e - s}f", f"    image: frames/{k + 1}.jpg", "    reviewed: false"]
        if k == 0 and sound:
            lines += ["    sounds:", f"      - {sound}"]
    (a.outdir / f"{name}.ad").write_text("\n".join(lines) + "\n")
    print(f"{a.outdir / (name + '.ad')}: {len(starts)} cuts, {total} frames "
          f"({float(total / info['rate']):.3f} s at {info['rate']} fps)")


if __name__ == "__main__":
    main()
