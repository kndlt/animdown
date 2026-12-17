#!/usr/bin/env python3
"""Render an Animdown file to a film, the way pandoc renders Markdown to HTML or PDF.

    uv run --with pyyaml --with pillow --with numpy python tools/render.py FILM.ad [OUT.mp4 | OUT.wav]

Needs ffmpeg. Without OUT it writes the file's `export:` path (or FILM.mp4 beside it). A .wav OUT writes the sound
mix only. This is the reference renderer for Animdown 1.1 (SPEC.md); it came from the exporter of the Blushed
animatic tools, so Blushed renders as it was presented.
"""
import math, re, subprocess, sys, tempfile
from fractions import Fraction
from pathlib import Path

import yaml

AUDIO = (".mp3", ".wav", ".m4a", ".aif", ".aiff", ".flac", ".ogg")
FILTERS = {"phone": "highpass=f=500,lowpass=f=3500"}
SOUND_KEYS = ["at", "file", "level", "crop", "from", "for", "until", "in", "out", "loop", "pitch", "fx", "label", "note", "reviewed"]
TEXT_KEYS = ["at", "text", "for", "until", "place", "size", "style", "in", "out", "wiggle", "note", "reviewed"]
POST_KEYS = ["paper", "vignette", "grain", "warm", "reviewed"]
FEATURES = {"fps-ratio", "colors", "camera"}           # what this renderer supports of revision 1.1 (SPEC 9): all of it
EASES = {"linear": lambda p: p, "in": lambda p: p * p, "out": lambda p: 1 - (1 - p) ** 2,
         "in-out": lambda p: 3 * p * p - 2 * p ** 3}
WIGGLES = 3                              # a wiggling text rocks about this many times a second
TEXT_PLACES = {"top": 0.16, "center": 0.5, "bottom": 0.82}       # where a text's middle sits, as a share of the height
# The plain style's typeface: the first of these that exists (SPEC 6.1: a film that needs the same letters everywhere
# names a font file in a style).
PLAIN_FONTS = [("/System/Library/Fonts/Supplemental/ChalkboardSE.ttc", 2), ("/System/Library/Fonts/Helvetica.ttc", 1),
               ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0)]
LABEL_FONTS = [("/System/Library/Fonts/Helvetica.ttc", 1), ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0)]


class AnimdownError(ValueError):
    pass


def num(v, what):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise AnimdownError(f"{what}: expected a number, got {v!r}")


def seconds(v, fps, what):
    """3, 3.5, "3s", "72f" -> seconds (SPEC 2.1)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*([sf])\s*", str(v))
    if not m:
        raise AnimdownError(f"{what}: expected a time like 2.5s or 60f, got {v!r}")
    return float(m.group(1)) / (fps if m.group(2) == "f" else 1)


def part(v):
    """A time inside until or crop (SPEC 5): a bare number there is seconds."""
    v = str(v).strip()
    return v if v[-1:] in ("s", "f") else v + "s"


def to_frames(v, fps, what):
    """A cut's length in whole frames (SPEC 4.1): rounded to the nearest, halves to the even one. Counted in exact
    fractions, so 2.5f is 2 frames and 1001 frames at 24000/1001 is 41.708333 s, not a rounded decimal."""
    seconds(v, fps, what)                                                  # the same errors as any time
    if isinstance(v, (int, float)):
        return round(Fraction(str(v)) * fps)                               # str: 0.1 is one tenth, not its binary float
    m = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*([sf])\s*", v)
    x = Fraction(m.group(1))
    return round(x if m.group(2) == "f" else x * fps)


def rgb(v, what):
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", str(v))
    if not m:
        raise AnimdownError(f"{what}: expected a colour like #000000, got {v!r}")
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4))


def known(d, keys):
    """SPEC 9: keys this spec doesn't define (and x- keys) are kept but ignored, never an error."""
    return {k: v for k, v in d.items() if k in keys}


def truetype(faces, size):
    from PIL import ImageFont
    for path, index in faces:
        try:
            return ImageFont.truetype(path, size, index=index)
        except OSError:
            pass
    return ImageFont.load_default(size)


class Film:
    def __init__(self, path, text=None, exists=None):
        """text: the YAML to use instead of reading path; exists: a file test."""
        self.path = Path(path).resolve()
        self.dir = self.path.parent
        self.exists = exists or (lambda p: p.exists())
        self.doc = yaml.safe_load(self.path.read_text() if text is None else text)
        if not isinstance(self.doc, dict) or "shots" not in self.doc:
            raise AnimdownError(f"{self.path.name}: needs a top-level 'shots:' list")
        if self.doc.get("animdown") != 1:
            raise AnimdownError(f"{self.path.name}: not an Animdown 1 file (the first line is 'animdown: 1')")
        missing = [str(r) for r in self.doc.get("requires") or [] if r not in FEATURES]
        if missing:                                  # SPEC 9: never render a different film than the one written
            raise AnimdownError(f"{self.path.name}: requires {', '.join(missing)}, which this renderer doesn't "
                                f"support (it knows {', '.join(sorted(FEATURES))})")
        self.styles = {}
        for name, st in (self.doc.get("styles") or {}).items():
            font = (str((self.dir / str(st["font"])).resolve()), 0) if st.get("font") else None
            color = str(st.get("color", "#ffffff"))
            under = self.dir / str(st["under"]) if st.get("under") else None
            if under and not self.exists(under):
                raise AnimdownError(f"styles {name}: under picture not found: {st['under']}")
            self.styles[name] = dict(font=font, fill=tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)),
                                     under=under, under_size=num(st.get("under-size", 0.25), f"styles {name} under-size"))
        fps = self.doc.get("fps", 24)
        if isinstance(fps, bool) or not re.fullmatch(r"[1-9]\d*(/[1-9]\d*)?", str(fps)):
            raise AnimdownError(f"fps: a whole number or a ratio like \"24000/1001\", got {fps!r}")
        self.fps = Fraction(str(fps))                 # exact: 24000/1001 stays 24000/1001 (SPEC 4.1)
        self.background = rgb(self.doc.get("background", "#ffffff"), "background")
        self.fade = rgb(self.doc["fade"], "fade") if "fade" in self.doc else None
        w, h = str(self.doc.get("size", "1920x1080")).lower().split("x")
        self.size = (int(w), int(h))
        self.title = str(self.doc.get("title", self.path.name.split(".")[0]))
        self.sound_root = (self.dir / str(self.doc.get("sounds", "."))).resolve()
        self.export_path = self.dir / str(self.doc.get("export", self.path.name.split(".")[0] + ".mp4"))
        self.cut_labels = self.doc.get("cut-labels", True) not in (False, "no")
        self.post = self._post(self.doc.get("post"), {}, "post")
        self.shots, self.cues, self.texts = [], [], []
        labels = set()
        for i, s in enumerate(self.doc["shots"]):
            where = f"shot #{i + 1}"
            if not isinstance(s, dict) or "shot" not in s or "time" not in s:
                raise AnimdownError(f"{where}: needs 'shot' and 'time'")
            label = str(s["shot"])
            where = f"shot {label}"
            if label in labels:
                raise AnimdownError(f"{where}: the label is used twice")
            labels.add(label)
            frames = to_frames(s["time"], self.fps, f"{where} time")
            if frames < 1:
                raise AnimdownError(f"{where}: time must be at least one frame")
            dialogue = []
            for d in s.get("dialogue") or []:
                if isinstance(d, dict):
                    dialogue += [[str(k), str(v)] for k, v in d.items()]
                else:
                    dialogue.append(["", str(d)])
            self.shots.append(dict(label=label, frames=frames, image=str(s.get("image", "")),
                                   action=str(s.get("action") or "").strip(), dialogue=dialogue,
                                   note=str(s.get("note") or "").strip(), reviewed=s.get("reviewed", True) is not False,
                                   card=s.get("card") is True, post=self._post(s.get("post"), self.post, f"{where} post"),
                                   fin=seconds(s.get("in") or 0, self.fps, f"{where} in"),      # the picture fades in from
                                   fout=seconds(s.get("out") or 0, self.fps, f"{where} out"),   # / out to the fade colour
                                   **self._colors(s, where), camera=self._camera(s.get("camera"), where)))
            for k, c in enumerate(s.get("sounds") or []):
                self.cues.append(self._cue(label, c, f"{where} sound #{k + 1}"))
            for k, t in enumerate(s.get("texts") or []):
                self.texts.append(self._text(label, t, f"{where} text #{k + 1}"))
        for t in self.texts:
            if t["style"] != "plain" and t["style"] not in self.styles:
                raise AnimdownError(f"shot {t['shot']} text {t['text']!r}: style {t['style']!r} is not in styles")
        for c in self.cues + self.texts:
            if c.get("until") not in (None, "end") and c["until"] not in labels:
                raise AnimdownError(f"shot {c['shot']} {c.get('file') or repr(c.get('text'))}: until {c['until']!r} is not a shot")

    def _colors(self, s, where):
        """SPEC 4.2: a cut's background, and the colour it fades to (its background unless it says otherwise)."""
        bg = rgb(s["background"], f"{where} background") if "background" in s else self.background
        fade = (rgb(s["fade"], f"{where} fade") if "fade" in s else self.fade) or bg
        return dict(background=bg, fade=fade)

    def _camera(self, c, where):
        """SPEC 4.3: None, or (from, to, at, for or None, ease), each framing (x, y, zoom)."""
        if c is None:
            return None
        if not isinstance(c, dict):
            raise AnimdownError(f"{where} camera: expected a framing or a move")

        def framing(f, what):
            f = f or {}
            if not isinstance(f, dict):
                raise AnimdownError(f"{what}: expected keys x, y, zoom")
            o = (num(f.get("x", 0.5), f"{what} x"), num(f.get("y", 0.5), f"{what} y"), num(f.get("zoom", 1), f"{what} zoom"))
            if o[2] <= 0:
                raise AnimdownError(f"{what} zoom: more than 0, got {f.get('zoom')!r}")
            return o

        move = "from" in c or "to" in c
        if move and any(k in c for k in ("x", "y", "zoom")):
            raise AnimdownError(f"{where} camera: a framing key next to from/to; put it inside one of them")
        if not move and any(k in c for k in ("at", "for", "ease")):
            raise AnimdownError(f"{where} camera: at, for and ease belong to a move (from, to)")
        if not move:
            f = framing(c, f"{where} camera")
            return (f, f, 0.0, None, "linear")
        ease = str(c.get("ease", "linear"))
        if ease not in EASES:
            raise AnimdownError(f"{where} camera ease: one of {', '.join(EASES)}, got {ease!r}")
        dur = seconds(c["for"], self.fps, f"{where} camera for") if "for" in c else None
        if dur is not None and dur <= 0:
            raise AnimdownError(f"{where} camera for: more than 0")
        return (framing(c.get("from"), f"{where} camera from"), framing(c.get("to"), f"{where} camera to"),
                seconds(c.get("at", 0), self.fps, f"{where} camera at"), dur, ease)

    def _post(self, p, base, where):
        """The look over the finished picture: the file's post:, or a shot's (false for none, or keys that override
        the file's). Returns {paper, vignette, grain, warm}, every one 0 to 1 and 0 meaning off."""
        if p is None:
            return dict(base)
        if p is False:
            return {}
        if not isinstance(p, dict):
            raise AnimdownError(f"{where}: expected keys ({', '.join(POST_KEYS)}) or false")
        p = known(p, POST_KEYS)
        o = dict(base)
        for k in POST_KEYS[:-1]:
            if k in p:
                o[k] = num(p[k], f"{where} {k}")
                if not 0 <= o[k] <= 1:
                    raise AnimdownError(f"{where} {k}: between 0 and 1, got {p[k]!r}")
        return {k: v for k, v in o.items() if v}

    def _text(self, label, t, where):
        """A text clip: words over the picture, timed like a sound (at, for or until; to the shot's end otherwise)."""
        if isinstance(t, str):
            t = {"text": t}
        t = known(t, TEXT_KEYS)
        if not str(t.get("text", "")).strip():
            raise AnimdownError(f"{where}: needs 'text'")
        place = str(t.get("place", "center"))
        if place not in TEXT_PLACES:
            raise AnimdownError(f"{where}: place is one of {', '.join(TEXT_PLACES)}")
        o = dict(shot=label, at=seconds(t.get("at", 0), self.fps, f"{where} at"), text=str(t["text"]), place=place,
                 size=num(t.get("size", 100), f"{where} size"), style=str(t.get("style", "plain")),
                 fin=num(t.get("in", 0), f"{where} in"), fout=num(t.get("out", 0), f"{where} out"),
                 reviewed=t.get("reviewed", True) is not False)
        if t.get("wiggle"):                                      # degrees it rocks to either side
            o["wig"] = num(t["wiggle"], f"{where} wiggle")
        if "for" in t:
            o["dur"] = seconds(t["for"], self.fps, f"{where} for")
        if "until" in t:
            m = re.fullmatch(r"\s*(\S+?)\s*(?:([+-])\s*(\d+(?:\.\d+)?[sf]?))?\s*", str(t["until"]))
            o["until"] = m.group(1)
            if m.group(2):
                o["until_at"] = seconds(part(m.group(2) + m.group(3)), self.fps, f"{where} until")
            o.pop("dur", None)
        return o

    def text_span(self, t, T, total):
        """(start, end) of a text clip in seconds: until a shot, for a length, or to its own shot's end."""
        start, dur = self.span(t, T, total)
        if dur is None:
            s = next(s for s in self.shots if s["label"] == t["shot"])
            dur = T[t["shot"]] + s["frames"] / self.fps - start
        return start, start + max(dur, 1 / self.fps)

    def _cue(self, label, c, where):
        c = known(c, SOUND_KEYS)
        if "file" not in c:
            raise AnimdownError(f"{where}: needs 'file'")
        o = dict(shot=label, at=seconds(c.get("at", 0), self.fps, f"{where} at"), file=str(c["file"]),
                 peak=num(c.get("level", -12), f"{where} level"))
        if "crop" in c:
            a, _, b = str(c["crop"]).partition("-")
            o["src"] = seconds(part(a), self.fps, f"{where} crop")
            if b.strip():
                o["dur"] = round(seconds(part(b), self.fps, f"{where} crop") - o["src"], 6)
        if "from" in c:
            o["src"] = seconds(c["from"], self.fps, f"{where} from")
        if "for" in c:
            o["dur"] = seconds(c["for"], self.fps, f"{where} for")
        if "until" in c:
            m = re.fullmatch(r"\s*(\S+?)\s*(?:([+-])\s*(\d+(?:\.\d+)?[sf]?))?\s*", str(c["until"]))
            o["until"] = m.group(1)
            if m.group(2):
                o["until_at"] = seconds(part(m.group(2) + m.group(3)), self.fps, f"{where} until")
            o.pop("dur", None)
        for k, ik in (("in", "fin"), ("out", "fout"), ("pitch", "pitch")):
            if k in c:
                o[ik] = num(c[k], f"{where} {k}")
        if c.get("loop"):
            o["loop"] = 1
        if "fx" in c:
            o["af"] = str(c["fx"])
        if "label" in c:
            o["label"] = str(c["label"])
        o["reviewed"] = c.get("reviewed", True) is not False
        return o

    # ---------- timing ----------
    def starts(self):
        T, f = {}, 0
        for s in self.shots:
            T[s["label"]] = float(f / self.fps)
            f += s["frames"]
        return T, float(f / self.fps)

    def check_ends(self):
        """SPEC 4.1: every clip ends after it starts."""
        T, total = self.starts()
        for c in self.cues + self.texts:
            what = f"shot {c['shot']} {'text ' + repr(c['text']) if 'text' in c else 'sound ' + c['file']}"
            if c.get("until") and c["until"] != "end" and c["until"] not in T:
                raise AnimdownError(f"{what}: until names no shot: {c['until']}")
            start, dur = self.span(c, T, total)
            if dur is not None and dur <= 0:
                raise AnimdownError(f"{what}: it ends at or before it starts")

    def span(self, c, T, total):
        """(start, duration or None) of a cue in seconds; None means 'to the end of the file'."""
        start = T[c["shot"]] + c["at"]
        if c.get("until"):
            end = (total if c["until"] == "end" else T[c["until"]]) + c.get("until_at", 0)
            return start, end - start
        return start, c.get("dur")

    def sound_path(self, name):
        p = self.sound_root / name
        if p.suffix.lower() in AUDIO and self.exists(p):
            return p
        for ext in AUDIO:
            if self.exists(p.with_name(p.name + ext)):
                return p.with_name(p.name + ext)
        raise AnimdownError(f"sound not found: {name} (looked in {self.sound_root})")

    def image_path(self, s):
        p = (self.dir / s["image"]).resolve()
        if not s["image"] or not self.exists(p):
            raise AnimdownError(f"shot {s['label']}: image not found: {s['image'] or '(none)'}")
        return p

    # ---------- export ----------
    def mix(self, wav):
        T, total = self.starts()
        args, chains, peaks, cues = [], [], {}, []
        for c in self.cues:                              # a sound that isn't there is left out, and said so
            try:
                cues.append((c, self.sound_path(c["file"])))
            except AnimdownError as e:
                print(f"warning: shot {c['shot']}: {e}; rendering without it", file=sys.stderr)
        for i, (c, path) in enumerate(cues):
            if path not in peaks:
                err = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                                     capture_output=True, text=True).stderr
                peaks[path] = float(re.search(r"max_volume: (-?[\d.]+) dB", err).group(1))
            if c.get("loop"):
                args += ["-stream_loop", "-1"]
            args += ["-i", str(path)]
            start, dur = self.span(c, T, total)
            f = ["aresample=48000", "aformat=channel_layouts=stereo"]
            if c.get("pitch"):
                f += [f"asetrate={48000 * c['pitch']:.0f}", "aresample=48000"]
            if c.get("af"):
                f.append(FILTERS.get(c["af"], c["af"]))
            f.append(f"atrim=start={c.get('src', 0)}" + (f":duration={dur}" if dur else ""))
            f.append("asetpts=PTS-STARTPTS")
            f.append(f"volume={c['peak'] - peaks[path]:.1f}dB")
            if c.get("fin"):
                f.append(f"afade=t=in:d={c['fin']}")
            if c.get("fout") and dur:
                f.append(f"afade=t=out:st={max(0, dur - c['fout'])}:d={c['fout']}")
            if start < 0:                                       # starts before the film: drop the part before 0
                f += [f"atrim=start={-start}", "asetpts=PTS-STARTPTS"]
            ms = max(0, int(round(start * 1000)))
            f.append(f"adelay={ms}|{ms}")
            chains.append(f"[{i}:a]{','.join(f)}[c{i}]")
        if not cues:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                            "-t", str(total), str(wav)], check=True)
            return
        # a silent track the film's full length goes into the mix, so silent shots at the end are never cut off
        # with the last sound (apad after amix did not pad when the last cue ended early)
        n = len(cues)
        args += ["-f", "lavfi", "-t", str(total), "-i", "anullsrc=r=48000:cl=stereo"]
        # (the silent track goes first: amix dropped a cue that was its first input when that cue was cropped and
        # delayed, so a mix whose first sound is such a cue came out silent)
        graph = (";".join(chains) + ";" + f"[{n}:a]" + "".join(f"[c{i}]" for i in range(n))
                 + f"amix=inputs={n + 1}:normalize=0:dropout_transition=0,"
                 + f"atrim=duration={total},alimiter=limit=0.89[out]")
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-filter_complex", graph, "-map", "[out]", str(wav)], check=True)

    def export(self, out=None):
        from PIL import Image, ImageDraw, ImageFont
        out = Path(out) if out else self.export_path
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.suffix.lower() == ".wav":
            self.mix(out)
            return out
        self.check_ends()
        W, H = self.size
        N = sum(s["frames"] for s in self.shots)          # every pass keeps exactly the film's frames (SPEC 4.1)
        font = truetype(LABEL_FONTS, round(36 * H / 1080))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            silent, wav = tmp / "silent.mp4", tmp / "mix.wav"
            # The picture, frame by frame, piped to the encoder: each frame is drawn at its own moment (SPEC 4.1), so
            # camera moves, fades and ratio frame rates are exact, and the same file gives the same frames.
            enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                                    "-framerate", str(self.fps), "-i", "-", "-frames:v", str(N), "-pix_fmt", "yuv420p",
                                    "-c:v", "libx264", "-crf", "20", "-preset", "fast", str(silent)], stdin=subprocess.PIPE)
            try:
                for s in self.shots:
                    for frame in self.cut_frames(s, W, H, font):
                        enc.stdin.write(frame)
                enc.stdin.close()
            except BrokenPipeError:
                pass
            if enc.wait():
                raise AnimdownError("ffmpeg failed while encoding the picture")
            if self.texts:                                       # the text clips, each faded in and out over the picture
                T, total = self.starts()
                ins, chain, last = [], [], "0:v"
                for k, t in enumerate(self.texts):
                    png = tmp / f"text{k:03d}.png"
                    a, b = self.text_span(t, T, total)
                    y = 0
                    f = ["format=rgba"]
                    if t.get("wig"):                             # rocks about its own middle: drawn in the frame's middle,
                        y = round(H * (TEXT_PLACES[t["place"]] - 0.5))   # turned there, then moved to its place
                        n = max(1, round((b - a) * WIGGLES))     # whole rocks, so it starts and ends upright
                        f.append(f"rotate=a='{t['wig']}*PI/180*sin(2*PI*{n}*(t-{a})/{b - a})':c=black@0")
                        t = {**t, "place": "center"}
                    text_overlay(t, W, H, self.styles).save(png)
                    ins += ["-loop", "1", "-framerate", str(self.fps), "-i", str(png)]
                    if t["fin"]:
                        f.append(f"fade=t=in:st={a}:d={t['fin']}:alpha=1")
                    if t["fout"]:
                        f.append(f"fade=t=out:st={max(a, b - t['fout'])}:d={t['fout']}:alpha=1")
                    chain.append(f"[{k + 1}:v]{','.join(f)}[t{k}]")
                    chain.append(f"[{last}][t{k}]overlay=x=0:y={y}:enable='gte(t,{a})*lt(t,{b})':shortest=1[v{k}]")
                    last = f"v{k}"
                texted = tmp / "texted.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), *ins, "-filter_complex", ";".join(chain),
                                "-map", f"[{last}]", "-r", str(self.fps), "-frames:v", str(N), "-pix_fmt", "yuv420p", "-c:v", "libx264",
                                "-crf", "20", "-preset", "fast", str(texted)], check=True)
                silent = texted
            if any(s["post"] for s in self.shots):              # the look, over picture and text alike
                silent = self.post_pass(silent, tmp)
            self.mix(wav)
            tmp_out = out.with_suffix(".tmp" + out.suffix)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-i", str(wav), "-map", "0:v", "-map", "1:a",
                            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-frames:v", str(N), "-t", f"{float(N / self.fps):.6f}", str(tmp_out)], check=True)
            tmp_out.replace(out)                                 # never leave a half-written video open in a player
        return out

    def cut_frames(self, s, W, H, font):
        """One cut's frames as raw RGB bytes: its drawing fitted on its background (SPEC 4.2), framed by its camera
        (4.3), labelled, and faded from and to its fade colour. A still cut is drawn once and repeated."""
        import numpy as np
        from PIL import Image, ImageDraw
        im = Image.open(self.image_path(s)).convert("RGB") if s["image"] else None

        def label(frame):
            if self.cut_labels and not s["card"]:               # a title or credit card shows no cut number
                ImageDraw.Draw(frame).text((round(24 * W / 1920), round(18 * H / 1080)), s["label"], font=font, fill="#E61E3C")
            return frame

        cam = s["camera"] if im else None
        if cam:
            (x0, y0, z0), (x1, y1, z1), at, dur, ease = cam
            sc0 = min(W / im.width, H / im.height)              # zoom 1: the drawing fitted whole
            pre = min(1.0, sc0 * max(z0, z1))                   # shrink big drawings once, well, before moving them
            src = im if pre >= 1 else im.resize((max(1, round(im.width * pre)), max(1, round(im.height * pre))), Image.LANCZOS)
            last = (s["frames"] - 1) / self.fps                  # without for, the move ends on the cut's last frame
            dur = dur if dur is not None else max(float(last) - at, 1e-9)

        def framed(t):
            p = EASES[ease](min(1.0, max(0.0, (t - at) / dur)))
            x, y, z = x0 + (x1 - x0) * p, y0 + (y1 - y0) * p, z0 * (z1 / z0) ** p
            r = sc0 * z * im.width / src.width                    # output pixels per source pixel
            cx, cy = x * src.width, y * src.height
            data = (1 / r, 0, (0.5 - W / 2) / r + cx - 0.5, 0, 1 / r, (0.5 - H / 2) / r + cy - 0.5)
            return label(src.transform((W, H), Image.AFFINE, data, resample=Image.BICUBIC, fillcolor=s["background"]))

        still = None
        if not cam or (z0, x0, y0) == (z1, x1, y1):
            if cam:
                still = framed(0.0)
            else:
                still = Image.new("RGB", (W, H), s["background"])   # a cut without an image is its background
                if im:
                    sc = min(W / im.width, H / im.height)
                    fit = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
                    still.paste(fit, ((W - fit.width) // 2, (H - fit.height) // 2))
                label(still)
            still_bytes = still.tobytes()
        d = s["frames"] / self.fps
        fade = np.array(s["fade"], dtype=np.float32)
        for k in range(s["frames"]):
            t = float(k / self.fps)
            m = 1.0                                              # how much of the picture shows: SPEC 4.2
            if s["fin"]:
                m = min(m, t / s["fin"])
            if s["fout"]:
                m = min(m, (float(d) - t) / s["fout"])
            m = max(0.0, m)
            if still is not None and m >= 1:
                yield still_bytes
                continue
            pic = still if still is not None else framed(t)
            if m >= 1:
                yield pic.tobytes()
            else:
                a = np.asarray(pic, dtype=np.float32)
                yield np.rint(a * m + fade * (1 - m)).astype(np.uint8).tobytes()

    def post_pass(self, video, tmp):
        """Lay each shot's post: look over the video. Shots that share a look share one set of filters, switched on
        for just their stretches of the film; the paper and the vignette are one still multiply layer. Moving grain
        costs bits like nothing else here (crf 20 alone made the 165 s film 160 MB), so the picture is held to 2 Mbit/s:
        with the sound, under 50 MB for three minutes."""
        W, H = self.size
        looks, x = {}, 0.0
        for s in self.shots:
            d = s["frames"] / self.fps
            if s["post"]:
                spans = looks.setdefault(tuple(sorted(s["post"].items())), [])
                if spans and abs(spans[-1][1] - x) < 1e-9:
                    spans[-1][1] = x + d
                else:
                    spans.append([x, x + d])
            x += d
        ins, chain, last = [], ["[0:v]format=gbrp[p0]"], "p0"
        for k, (look, spans) in enumerate(looks.items()):
            p, on = dict(look), "+".join(f"gte(t,{a:.6f})*lt(t,{b:.6f})" for a, b in spans)
            if p.get("paper") or p.get("vignette"):
                png = tmp / f"post{k}.png"
                post_layer(W, H, p.get("paper", 0), p.get("vignette", 0)).save(png)
                ins += ["-loop", "1", "-i", str(png)]
                chain += [f"[{len(ins) // 4}:v]format=gbrp[m{k}]",
                          f"[{last}][m{k}]blend=all_mode=multiply:shortest=1:enable='{on}',format=gbrp[b{k}]"]
                last = f"b{k}"
            f = []
            if p.get("grain"):                                   # in luma only: grey grain, no coloured speckle
                f += ["format=yuv444p", f"noise=c0s={round(p['grain'] * 100)}:c0f=t+u:all_seed={1234 + k}:enable='{on}'"]
            if p.get("warm"):                                    # cream paper: the light end of the picture warmed
                w = p["warm"]
                f += ["format=gbrp", f"colorbalance=rh={w * .75:.4f}:gh={w * .375:.4f}:bh={-w:.4f}:enable='{on}'"]
            if f:
                chain.append(f"[{last}]{','.join(f)},format=gbrp[g{k}]")
                last = f"g{k}"
        chain.append(f"[{last}]format=yuv420p[out]")
        out = tmp / "post.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), *ins, "-filter_complex", ";".join(chain),
                        "-map", "[out]", "-r", str(self.fps), "-frames:v", str(sum(s["frames"] for s in self.shots)), "-c:v", "libx264", "-crf", "20", "-preset", "fast",
                        "-maxrate", "2M", "-bufsize", "4M",
                        "-threads", "1",                 # x264's bitrate cap is only deterministic on one thread
                        str(out)], check=True)
        return out


def post_layer(W, H, paper, vignette):
    """The still part of the post: look, one greyscale layer to multiply over the picture (white = untouched):
    paper tooth (fine speckle and soft blotches; paper is how dark its darkest specks get) times a vignette that
    darkens toward the corners (by vignette at the corners themselves, nothing in the middle)."""
    from PIL import Image, ImageChops, ImageFilter
    k = W / 1920
    import numpy as np
    rng = np.random.default_rng(0)                       # seeded: the same file renders the same paper every time
    noise = lambda w, h, sigma: Image.fromarray(np.clip(rng.normal(128, sigma, (h, w)), 0, 255).astype(np.uint8), "L")
    fine = noise(W, H, 40).filter(ImageFilter.GaussianBlur(0.7 * k))
    soft = noise(W // 8, H // 8, 60).filter(ImageFilter.GaussianBlur(2)).resize((W, H), Image.BICUBIC)
    m = ImageChops.add(fine, soft, scale=2).point(lambda v: max(0, min(255, round(255 - paper * abs(v - 128) * 2))))
    g = Image.radial_gradient("L").resize((W, H), Image.BICUBIC)          # 0 in the middle, 255 at the corners
    v = g.point(lambda d: round(255 - vignette * 255 * max(0, (d / 255 - 0.35) / 0.65) ** 2))
    return ImageChops.multiply(m, v)


def text_overlay(t, W, H, styles):
    """A text clip drawn on a transparent W x H frame: letters with a dark outline (readable on any picture), in its
    style's font and colour, and the style's under picture centred below the last line (SPEC 6.1)."""
    from PIL import Image, ImageDraw
    k = H / 1080
    size = round(t["size"] * k)
    st = styles.get(t["style"], {})
    font = truetype([st["font"]] if st.get("font") else PLAIN_FONTS, size)
    fill = st.get("fill", (255, 255, 255))
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lines = t["text"].split("\n")
    lh = size * 1.18
    y = H * TEXT_PLACES[t["place"]] - lh * len(lines) / 2
    for line in lines:
        w = d.textlength(line, font=font)
        d.text(((W - w) / 2, y), line, font=font, fill=fill, stroke_width=max(2, round(size * 0.065)), stroke_fill=(24, 24, 24))
        y += lh
    if st.get("under"):
        pic = Image.open(st["under"]).convert("RGBA")
        h = max(1, round(size * st["under_size"]))
        pic = pic.resize((max(1, round(pic.width * h / pic.height)), h), Image.LANCZOS)
        im.alpha_composite(pic, (round((W - pic.width) / 2), round(y)))
    return im


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    try:
        out = Film(argv[0]).export(argv[1] if len(argv) > 1 else None)
    except AnimdownError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
