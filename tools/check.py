"""Check an Animdown 1 file: the first line, the YAML subset, the schema, and the rules a schema can't say.

    uv run --with pyyaml --with jsonschema python tools/check.py FILE.ad [...]

Prints errors (the file breaks the spec) and warnings (probably a mistake), and exits 1 if any file has an error.
"""
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema" / "animdown-1.schema.json").read_text())
UNTIL = re.compile(r"([A-Za-z0-9_.]+?)(?:([+-])([0-9]+(?:\.[0-9]+)?[sf]?))?")
JSON_NUMBER = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")
KNOWN = {
    "film": set(SCHEMA["properties"]),
    "shot": set(SCHEMA["$defs"]["shot"]["properties"]),
    "sound": set(SCHEMA["$defs"]["sound"]["properties"]),
    "text": set(SCHEMA["$defs"]["text"]["properties"]),
    "post": set(SCHEMA["$defs"]["post"]["properties"]),
    "style": set(SCHEMA["$defs"]["style"]["properties"]),
    "camera": set(SCHEMA["$defs"]["framing"]["properties"]) | set(SCHEMA["$defs"]["camera"]["allOf"][1]["properties"]),
    "framing": set(SCHEMA["$defs"]["framing"]["properties"]),
}
FEATURES = {"fps-ratio", "colors", "camera"}          # revision 1.1 (SPEC 9)

# How YAML 1.2's core schema reads a plain scalar. PyYAML reads YAML 1.1; a value both read the same way is portable.
CORE_12 = [
    ("null", re.compile(r"~|null|Null|NULL|")),
    ("bool", re.compile(r"true|True|TRUE|false|False|FALSE")),
    ("int", re.compile(r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+")),
    ("float", re.compile(r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?|[-+]?\.(inf|Inf|INF)|\.nan|\.NaN|\.NAN")),
]
TAG_11 = {"tag:yaml.org,2002:null": "null", "tag:yaml.org,2002:bool": "bool", "tag:yaml.org,2002:int": "int",
          "tag:yaml.org,2002:float": "float", "tag:yaml.org,2002:str": "str", "tag:yaml.org,2002:timestamp": "date"}


def kind_12(v):
    return next((k for k, rx in CORE_12 if rx.fullmatch(v)), "str")


def seconds(v, fps):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.fullmatch(r"([+-]?[0-9]+(?:\.[0-9]+)?)([sf])", str(v).strip())
    return float(m.group(1)) / (fps if m.group(2) == "f" else 1) if m else None


def frames(v, fps):
    """SPEC 4.1: a cut is whole frames, rounded to the nearest, halves to the even one. Counted exactly, in fractions,
    so a ratio fps (24000/1001) never drifts."""
    m = re.fullmatch(r"([+-]?[0-9]+(?:\.[0-9]+)?)([sf]?)", str(v).strip())
    if not m or (m.group(2) == "" and not isinstance(v, (int, float))):
        return 0
    x = Fraction(m.group(1))
    return round(x if m.group(2) == "f" else x * fps)


def part(v):
    """A time inside until or crop: a bare number there is seconds."""
    return v if v[-1:] in ("s", "f") else v + "s"


def load_json(text, errors):
    def pairs(items):
        seen = set()
        for k, _ in items:
            if k in seen:
                errors.append(f"the key {k!r} appears twice in one object")
            seen.add(k)
        return dict(items)

    def bad_constant(c):
        raise ValueError(f"{c} is not a JSON number")

    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=bad_constant)
    except ValueError as e:
        errors.append(f"not valid JSON: {e}")


def load_yaml(text, errors, warnings):
    """Section 1.1, on the YAML as written: no anchors, aliases, tags, merge keys or second documents; no key twice;
    keys are strings; every plain value reads the same in YAML 1.1 and 1.2 and is a JSON value."""
    try:
        tokens = list(yaml.scan(text))
        node = yaml.compose(text)
    except yaml.YAMLError as e:
        errors.append(f"not valid YAML (or more than one document): {e}")
        return None
    for tok in tokens:
        if isinstance(tok, (yaml.AnchorToken, yaml.AliasToken)):
            errors.append(f"line {tok.start_mark.line + 1}: anchors and aliases are not allowed")
        elif isinstance(tok, yaml.TagToken):
            errors.append(f"line {tok.start_mark.line + 1}: tags are not allowed")
    if sum(isinstance(t, yaml.DocumentStartToken) for t in tokens) > 1:
        errors.append("only one document is allowed")

    def scalar(n, path, is_key=False):
        line = f"line {n.start_mark.line + 1}"
        if n.style is not None:                          # quoted, or a block scalar: always a string
            return
        k11, k12 = TAG_11.get(n.tag, "str"), kind_12(n.value)
        if is_key and k11 != "str":
            errors.append(f"{line}: the key {n.value!r} must be quoted: keys are strings")
        elif k11 != k12 or k11 == "date":
            hint = "; write times as 90s or 2160f" if ":" in n.value else ""
            errors.append(f"{line}: {n.value!r} reads differently in YAML 1.1 and 1.2: quote it{hint} (section 1.1)")
        elif k11 == "bool" and n.value not in ("true", "false"):
            errors.append(f"{line}: write booleans as true or false, not {n.value!r}")
        elif k11 in ("int", "float") and not JSON_NUMBER.fullmatch(n.value):
            errors.append(f"{line}: {n.value!r} is not a plain JSON number (no leading zeros, inf or nan); "
                          "quote it if it is text")
        elif len(path) == 3 and path[0] == "shots" and path[2] == "shot" and k11 != "str" and not re.fullmatch(r"0|[1-9][0-9]*", n.value):
            errors.append(f"{line}: shot {n.value!r} must be quoted (section 2.2)")

    def walk(n, path):
        if isinstance(n, yaml.MappingNode):
            clip = len(path) == 4 and path[0] == "shots" and path[2] in ("sounds", "texts")
            if clip and not n.flow_style:
                warnings.append(f"line {n.start_mark.line + 1}: write a clip as one flow mapping on one line")
            seen = set()
            for k, v in n.value:
                if k.tag == "tag:yaml.org,2002:merge" or k.value == "<<":
                    errors.append(f"line {k.start_mark.line + 1}: merge keys are not allowed")
                if isinstance(k, yaml.ScalarNode):
                    scalar(k, path, is_key=True)
                    if k.value in seen:
                        errors.append(f"line {k.start_mark.line + 1}: the key {k.value!r} appears twice")
                    seen.add(k.value)
                walk(v, path + [k.value if isinstance(k, yaml.ScalarNode) else "?"])
        elif isinstance(n, yaml.SequenceNode):
            for i, v in enumerate(n.value):
                walk(v, path + [i])
        elif isinstance(n, yaml.ScalarNode):
            scalar(n, path)

    if node is not None:
        walk(node, [])
    if errors:
        return None
    return yaml.safe_load(text)


def check(path):
    errors, warnings = [], []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return [f"can't read it as UTF-8 text: {e}"], warnings
    if text.startswith("﻿"):
        return ["starts with a byte order mark"], warnings
    if text.lstrip().startswith("{"):                   # a file written as JSON (section 1)
        doc = load_json(text, errors)
        if isinstance(doc, dict) and doc.get("animdown") != 1:
            errors.append('a JSON file needs the top-level member "animdown": 1')
    else:
        if text.split("\n", 1)[0] != "animdown: 1":
            errors.append("the first line must be exactly 'animdown: 1'")
        doc = load_yaml(text, errors, warnings)
    if errors or doc is None:
        return errors or ["the file is empty"], warnings

    schema_errors = sorted(jsonschema.Draft202012Validator(SCHEMA).iter_errors(doc), key=lambda e: list(e.path))
    for e in schema_errors:
        errors.append(f"{'/'.join(map(str, e.path)) or '(top)'}: {e.message}")
    if errors:                                          # the rules below assume the shapes the schema checks
        return errors, warnings

    def unknown(obj, kind, where):
        if isinstance(obj, dict):
            for k in obj:
                if k not in KNOWN[kind] and not k.startswith("x-"):
                    warnings.append(f"{where}: unknown key {k!r} (a typo, or from a later revision?)")

    unknown(doc, "film", "(top)")
    unknown(doc.get("post"), "post", "post")
    for name, st in (doc.get("styles") or {}).items():
        unknown(st, "style", f"styles/{name}")
    for r in doc.get("requires") or []:
        if r not in FEATURES:
            warnings.append(f"requires {r!r}: Animdown 1.1 defines no such feature, so a renderer will refuse this file")
    shots = doc["shots"]
    used = {"fps-ratio": isinstance(doc.get("fps"), str),
            "colors": any("background" in o or "fade" in o for o in [doc, *shots]),
            "camera": any("camera" in s for s in shots)}
    for name, yes in used.items():                     # SPEC 9: an older renderer would render a different film
        if yes and name not in (doc.get("requires") or []):
            errors.append(f"the file uses {name} but doesn't list it in requires")
    for s in shots:
        cam = s.get("camera")
        if isinstance(cam, dict):
            unknown(cam, "camera", f"shot {s['shot']} camera")
            for k in ("from", "to"):
                unknown(cam.get(k), "framing", f"shot {s['shot']} camera {k}")
    styles = {"plain"} | set(doc.get("styles") or {})
    fps = Fraction(doc.get("fps", 24))

    T, at, seen = {}, 0, set()                          # each shot's start, in seconds (section 4.1)
    for s in doc["shots"]:
        sid = str(s["shot"])
        if sid in seen:
            errors.append(f"shot {sid}: the id is used twice")
        seen.add(sid)
        n = frames(s["time"], fps)
        if n < 1:
            errors.append(f"shot {sid}: time {s['time']!r} is {n} frames at {fps} fps; a cut is at least one frame")
        T.setdefault(sid, at / fps)
        at += max(n, 0)
    total = at / fps

    def point(until):
        m = UNTIL.fullmatch(str(until))
        if not m or (m.group(1) != "end" and m.group(1) not in T):
            return None
        base = total if m.group(1) == "end" else T[m.group(1)]
        return base + (seconds(part(m.group(2) + m.group(3)), fps) if m.group(2) else 0)

    for s in doc["shots"]:
        sid = str(s["shot"])
        unknown(s, "shot", f"shot {sid}")
        if isinstance(s.get("post"), dict):
            unknown(s["post"], "post", f"shot {sid} post")
        for kind, items in (("sound", s.get("sounds") or []), ("text", s.get("texts") or [])):
            for n, c in enumerate(items, 1):
                if not isinstance(c, dict):
                    continue
                where = f"shot {sid} {kind} #{n}"
                unknown(c, kind, where)
                start = T[sid] + seconds(c.get("at", 0), fps)
                end = None
                if "for" in c:
                    if seconds(c["for"], fps) <= 0:
                        errors.append(f"{where}: for must be more than 0")
                    end = start + seconds(c["for"], fps)
                if "crop" in c:
                    a, _, b = c["crop"].partition("-")
                    if b.strip():
                        if seconds(part(b.strip()), fps) <= seconds(part(a.strip()), fps):
                            errors.append(f"{where}: crop {c['crop']!r} ends before it starts")
                        elif "until" not in c:
                            end = start + seconds(part(b.strip()), fps) - seconds(part(a.strip()), fps)
                if "until" in c:
                    end = point(c["until"])
                    if end is None:
                        errors.append(f"{where}: until {c['until']!r} names no shot")
                    elif end <= start:
                        errors.append(f"{where}: until {c['until']!r} is at or before the clip's start")
                if kind == "text" and end is None and "until" not in c:
                    end = T[sid] + frames(s["time"], fps) / fps
                if end is not None and (end <= 0 or start >= total):
                    warnings.append(f"{where}: it falls wholly outside the film")
                if kind == "sound":
                    ends = "for" in c or "until" in c or ("crop" in c and not c["crop"].rstrip().endswith("-"))
                    if "out" in c and not ends:
                        warnings.append(f"{where}: out has no effect without an end (for, until, or crop with an end)")
                    if c.get("loop") and not ("for" in c or "until" in c):
                        errors.append(f"{where}: loop needs for or until")
                if kind == "text" and c.get("style", "plain") not in styles:
                    errors.append(f"{where}: style {c['style']!r} is not defined in styles")
    return errors, warnings


def main(paths):
    bad = False
    for p in paths:
        try:
            errors, warnings = check(p)
        except Exception as e:                          # one broken file never stops the others being checked
            errors, warnings = [f"the checker failed on it: {type(e).__name__}: {e}"], []
        for e in errors:
            print(f"{p}: error: {e}")
        for w in warnings:
            print(f"{p}: warning: {w}")
        if not errors:
            print(f"{p}: ok ({len(warnings)} warnings)")
        bad |= bool(errors)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if sys.argv[1:] else print(__doc__) or 2)
