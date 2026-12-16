"""Check an Animdown 1 file: the first line, the YAML subset, the schema, and the rules a schema can't say.

    uv run --with pyyaml --with jsonschema python tools/check.py FILE.ad [...]

Prints errors (the file breaks the spec) and warnings (probably a mistake), and exits 1 if any file has an error.
"""
import json
import re
import sys
from pathlib import Path

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema" / "animdown-1.schema.json").read_text())
YAML_WORDS = {"y", "n", "yes", "no", "on", "off", "true", "false", "null"}
ID = re.compile(r"[A-Za-z0-9_.]+")
UNTIL = re.compile(r"([A-Za-z0-9_.]+?)(?:([+-])([0-9]+(?:\.[0-9]+)?[sf]?))?")
KNOWN = {
    "film": set(SCHEMA["properties"]),
    "shot": set(SCHEMA["$defs"]["shot"]["properties"]),
    "sound": set(SCHEMA["$defs"]["sound"]["properties"]),
    "text": set(SCHEMA["$defs"]["text"]["properties"]),
    "post": set(SCHEMA["$defs"]["post"]["properties"]),
    "style": set(SCHEMA["$defs"]["style"]["properties"]),
}


def plain_id_ok(v):
    """Section 2.2: an id may go unquoted only if YAML 1.1 and 1.2 both read it as text, or it is a whole number
    without leading zeros."""
    if re.fullmatch(r"0|[1-9][0-9]*", v):
        return True
    if v.lower() in YAML_WORDS or "_" in v or "." in v:
        return False
    if re.fullmatch(r"[+-]?[0-9]+([eE][+-]?[0-9]+)?", v) or re.fullmatch(r"0[xob][0-9a-fA-F]+", v):
        return False
    return isinstance(yaml.safe_load(v), str)


def check(path):
    errors, warnings = [], []
    text = Path(path).read_text(encoding="utf-8")
    if text.startswith("﻿"):
        errors.append("starts with a byte order mark")
    if text.split("\n", 1)[0].rstrip() != "animdown: 1":
        errors.append("the first line must be exactly 'animdown: 1'")

    # Section 1.1: no anchors, aliases, tags, merge keys or multiple documents.
    docs = 0
    for tok in yaml.scan(text):
        if isinstance(tok, (yaml.AnchorToken, yaml.AliasToken)):
            errors.append(f"line {tok.start_mark.line + 1}: anchors and aliases are not allowed")
        elif isinstance(tok, yaml.TagToken):
            errors.append(f"line {tok.start_mark.line + 1}: tags are not allowed")
        elif isinstance(tok, yaml.DocumentStartToken):
            docs += 1
    if docs > 1:
        errors.append("only one document is allowed")

    # Plain scalars, as written: ids that need quotes, and times written like 1:30.
    def walk(node, key=None):
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                if k.value == "<<":
                    errors.append(f"line {k.start_mark.line + 1}: merge keys are not allowed")
                walk(v, k.value)
        elif isinstance(node, yaml.SequenceNode):
            for v in node.value:
                walk(v, key)
        elif isinstance(node, yaml.ScalarNode) and node.style is None:
            line = node.start_mark.line + 1
            if key in ("shot", "until"):
                head = UNTIL.fullmatch(node.value).group(1) if key == "until" and UNTIL.fullmatch(node.value) else node.value
                if node.value == head and not plain_id_ok(node.value):
                    errors.append(f"line {line}: {key} {node.value!r} must be quoted (section 2.2)")
            if re.fullmatch(r"[0-9]+:[0-9]+(:[0-9]+)?(\.[0-9]+)?", node.value):
                errors.append(f"line {line}: {node.value!r} reads as base-60 in YAML 1.1; write times as 90s or 2160f")

    walk(yaml.compose(text))

    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return errors + [f"not valid YAML: {e}"], warnings
    for e in sorted(jsonschema.Draft202012Validator(SCHEMA).iter_errors(doc), key=lambda e: list(e.path)):
        errors.append(f"{'/'.join(map(str, e.path)) or '(top)'}: {e.message}")
    if not isinstance(doc, dict) or not isinstance(doc.get("shots"), list):
        return errors, warnings

    def unknown(obj, kind, where):
        if isinstance(obj, dict):
            for k in obj:
                if k not in KNOWN[kind] and not str(k).startswith("x-"):
                    warnings.append(f"{where}: unknown key {k!r} (a typo, or from a later revision?)")

    unknown(doc, "film", "(top)")
    unknown(doc.get("post"), "post", "post")
    styles = {"plain"} | set(doc.get("styles") or {})
    for name, st in (doc.get("styles") or {}).items():
        unknown(st, "style", f"styles/{name}")

    ids = []
    for s in doc["shots"]:
        if isinstance(s, dict) and "shot" in s:
            ids.append(str(s["shot"]))
    seen = set()
    for i in ids:
        if i in seen:
            errors.append(f"shot {i}: the id is used twice")
        seen.add(i)
    idset = set(ids)

    for s in doc["shots"]:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("shot"))
        unknown(s, "shot", f"shot {sid}")
        if isinstance(s.get("post"), dict):
            unknown(s["post"], "post", f"shot {sid} post")
        for kind, items in (("sound", s.get("sounds") or []), ("text", s.get("texts") or [])):
            for n, c in enumerate(items, 1):
                if not isinstance(c, dict):
                    continue
                where = f"shot {sid} {kind} #{n}"
                unknown(c, kind, where)
                if "until" in c:
                    m = UNTIL.fullmatch(str(c["until"]))
                    if m and m.group(1) != "end" and m.group(1) not in idset:
                        errors.append(f"{where}: until {c['until']!r} names no shot")
                if kind == "sound":
                    ends = "for" in c or "until" in c or ("crop" in c and not str(c["crop"]).rstrip().endswith("-"))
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
        errors, warnings = check(p)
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
