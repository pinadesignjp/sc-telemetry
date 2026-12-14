"""The settings form for a force feedback script that keeps its settings in a JSON file (SC-FFB's settings.json).

Reads settings.json and settings.example.json from the script's folder (never imports the script: SC-FFB's bridge.py
parses its arguments at import time). What the example holds decides how a key is shown: a fraction (0.0-1.0) is a
strength slider, a whole number a number field, text a text field. "_key" entries are help text and are never changed.
Keys the example has but settings.json doesn't are shown at their default and only written once changed.

Saving changes only the values that changed, in place, so the file keeps its own layout and comments; keys that
weren't in the file are added at the end. A missing settings.json starts as a copy of the example.
"""
import json
import os
import re

NUMBER = r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
STRING = r'"(?:[^"\\]|\\.)*"'


def paths(folder, args=""):
    """(settings.json, settings.example.json) for this folder; '--settings FILE' in the script's arguments wins."""
    parts = (args or "").split()
    path = os.path.join(folder, "settings.json")
    if "--settings" in parts and parts.index("--settings") + 1 < len(parts):
        given = parts[parts.index("--settings") + 1]
        path = given if os.path.isabs(given) else os.path.join(folder, given)
    return path, os.path.join(folder, "settings.example.json")


def _read(path):
    """(text, data) or (None, None) if the file isn't there. A broken file raises ValueError."""
    try:
        with open(path, encoding="utf-8", newline="") as f:     # newline="": CRLF files stay CRLF
            text = f.read()
    except OSError:
        return None, None
    data = json.loads(text.lstrip("\ufeff"))                  # a BOM (some editors add one) is kept as it is
    if not isinstance(data, dict):
        raise ValueError(f"{os.path.basename(path)} isn't a list of settings")
    return text, data


def _kind(ref):
    if isinstance(ref, bool):
        return None                                   # no switches yet; left untouched
    if isinstance(ref, float) and 0.0 <= ref <= 1.0:
        return "slider"
    if isinstance(ref, (int, float)):
        return "number"
    if isinstance(ref, str):
        return "text"
    return None                                       # lists / objects: left untouched


def load(folder, args=""):
    """dict(path, exists, text, intro, items) or raises ValueError (broken file / nothing to show).
    items: dicts with key, kind (slider / number / text), value, default, in_file, help."""
    path, example_path = paths(folder, args)
    text, data = _read(path)
    ex_text, example = _read(example_path)
    if data is None and example is None:
        raise ValueError(f"no settings.json or settings.example.json in {folder}")
    exists = data is not None
    data = data if exists else dict(example)
    example = example or {}
    if not exists:
        text = ex_text                                # a new settings.json starts as a copy of the example
    order = [k for k in example if not k.startswith("_")] + [k for k in data if not k.startswith("_") and k not in example]
    comments = {k[1:]: v for src in (example, data) for k, v in src.items() if k.startswith("_") and isinstance(v, str)}
    items = []
    for key in order:
        ref = example[key] if key in example else data[key]
        kind = _kind(ref)
        if kind is None:
            continue
        value = data.get(key, example.get(key))
        if kind == "slider" and not isinstance(value, (int, float)):
            value = ref
        items.append({"key": key, "kind": kind, "value": value, "default": example.get(key), "in_file": key in data,
                      "help": comments.get(key, "")})
    used = {i["key"] for i in items}
    intro = []
    for name, help_text in comments.items():          # group help ("_fire" -> fire-joy ...) goes on the first key
        if name in used:
            continue
        first = next((i for i in items if i["key"].startswith(name + "-") or i["key"].startswith(name + "_")), None)
        if first is not None and not first["help"]:
            first["help"] = help_text
        elif first is None:
            intro.append(help_text)
    sliders = [i for i in items if i["kind"] == "slider"]
    sliders.sort(key=lambda i: i["key"] != "master")  # master first, the rest in file order
    fields = [i for i in items if i["kind"] != "slider"]
    return {"path": path, "exists": exists, "text": text, "intro": intro, "items": fields + sliders}


def _value(v):
    if isinstance(v, float):
        v = round(v, 3)
    return json.dumps(v, ensure_ascii=False)


def apply(text, changes):
    """The file's text with the changed values put in; keys not in it are added at the end."""
    nl = "\r\n" if "\r\n" in text else "\n"
    before = json.loads(text.lstrip("\ufeff"))
    out, new = text, []
    for key, value in changes.items():
        if key in before:
            pattern = re.compile(r'("' + re.escape(key) + r'"\s*:\s*)(' + NUMBER + "|" + STRING + ")")
            out, n = pattern.subn(lambda m: m.group(1) + _value(value), out, count=1)
            if n:
                continue
        new.append((key, value))
    if new:
        end = out.rindex("}")
        head = out[:end].rstrip()
        comma = "" if head.endswith("{") else ","
        added = ("," + nl).join(f'  "{k}": {_value(v)}' for k, v in new)
        out = head + comma + nl + nl + added + nl + out[end:]
    expected = dict(before, **changes)
    if json.loads(out.lstrip("\ufeff")) != expected:   # something unusual in the file: write it plainly instead
        out = ("\ufeff" if text.startswith("\ufeff") else "") + json.dumps(expected, indent=2, ensure_ascii=False) + nl
    return out


def save(form, changes):
    """Write the changes into the form's file. Raises OSError / ValueError."""
    text = apply(form["text"], changes)
    tmp = form["path"] + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, form["path"])
    return text
