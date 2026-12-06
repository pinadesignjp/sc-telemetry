"""Stream Deck side of the bridge.

The Elgato plugin is a thin terminal: it says hello, tells us which keys are on screen and how each
is set up, and passes key down/up on. We decide what every key looks like (faces.py) and what a tap or
a hold does, and send a key's face only when it changes.

Key settings (stored by Stream Deck, edited in the plugin's settings panel):
  field  what the key shows (faces.FIELDS; "none" = plain button)
  style  how it shows it (one of the field's styles)
  label  optional text override ("A|B" = two lines on a plain button)
  hint   optional small bottom line; default "tap" / "hold" / "tap · hold" from the actions
  tap    game action on a short press ("" = none), or custom keys "key:lalt+n" / "key:lalt+n@700" (ms held)
  hold   game action when held >= HOLD_S ("" = none; then tap fires on key down, no waiting)

Protocol v2 (JSON over the MFD websocket, ws://127.0.0.1:8765):
  plugin -> bridge  {"hello": "streamdeck", "v": 2, "plugin": "0.3.0"}
  bridge -> plugin  {"hello": "bridge", "v": 2, "bridge": "0.3.0"}   (v = the plugin's version if older)
  plugin -> bridge  {"deck": "appear", "ctx": id, "settings": {...}, "coords": {...}}
  plugin -> bridge  {"deck": "disappear", "ctx": id}
  plugin -> bridge  {"deck": "down" | "up", "ctx": id}
  bridge -> plugin  {"deck": "face", "ctx": id, "svg": "<svg ...>"}
  settings panel -> bridge  {"catalog": 1}   ->  {"catalog": {"fields", "styles", "actions", "keynames", "hold_s"}}
v1 (plugin 0.1): {"deck": "press", "ctx": id} = a tap; old "face"/"press" settings map to field/tap.
Deck clients never get raw telemetry frames.
"""
import asyncio
import json
import time

import faces

PROTO = 2
BRIDGE_VERSION = "?"           # set by bridge.py
MIN_INTERVAL = 0.15            # seconds between faces for one key (~7 Hz max)
HOLD_S = 0.45                  # press longer than this = hold
FLASH_S = 0.18                 # success flash
FAIL_S = 0.5                   # red border on the pressed key
ALERT_FAIL_S = 2.5             # how long the Alerts key shows why a press failed
TICK_S = 0.1                   # redraw check for blinks / overlays

DEFAULTS = {"field": "gear", "style": "", "label": "", "hint": "", "tap": "v_toggle_landing_system", "hold": ""}

decks = {}                     # ws -> {"keys": {ctx: key}, "plugin": str, "v": int}
cx = faces.Context()
state = {"latest": {"status": "starting"}, "failure": None}    # failure: (why, until) for the Alerts key
press_cb = None                # bridge.handle_press(ws, action, ctx) -> (ok, why) | None
catalog_actions = lambda: []   # set by the bridge: list of {"id", "name", "bound", "keys"}
catalog_keynames = lambda: []  # set by the bridge: key names custom keys may use


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ---------------------------------------------------------------- settings
def normalise(settings):
    s = dict(settings or {})
    if "face" in s and "field" not in s:          # plugin 0.1 settings
        s["field"] = s.pop("face")
    if "press" in s and "tap" not in s:
        s["tap"] = s.pop("press")
    if not s:                                     # a freshly placed key: the gear key, as in 0.1
        return dict(DEFAULTS)
    out = {k: s.get(k, "") for k in DEFAULTS}
    out["field"] = out["field"] or "none"
    return out


# ---------------------------------------------------------------- clients
def is_deck(ws):
    return ws in decks


def count():
    return len(decks)


async def _send(ws, obj):
    try:
        await ws.send(json.dumps(obj, separators=(",", ":")))
        return True
    except Exception:
        return False


async def hello(ws, msg):
    v = msg.get("v") or 1
    decks[ws] = {"keys": {}, "plugin": str(msg.get("plugin", "?")), "v": v}
    log(f"stream deck connected (plugin {decks[ws]['plugin']}, protocol v{v})")
    if v > PROTO:
        log(f"  plugin speaks v{v}, this bridge v{PROTO}: update the bridge")
    await _send(ws, {"hello": "bridge", "v": min(v, PROTO), "bridge": BRIDGE_VERSION})


def remove(ws):
    d = decks.pop(ws, None)
    if d is not None:
        for key in d["keys"].values():
            if key.get("hold_task"):
                key["hold_task"].cancel()
        log("stream deck disconnected")


async def catalog(ws):
    await _send(ws, {"catalog": {"fields": faces.catalog_fields(), "styles": faces.catalog_styles(),
                                 "actions": catalog_actions(), "keynames": catalog_keynames(),
                                 "hold_s": HOLD_S}})


async def message(ws, msg):
    """Handle a deck message. Returns True if it was one."""
    d = decks.get(ws)
    kind = msg.get("deck")
    if d is None or kind is None:
        return False
    ctx = msg.get("ctx")
    key = d["keys"].get(ctx)
    if kind == "appear" and ctx:
        old = key or {}
        d["keys"][ctx] = {"settings": normalise(msg.get("settings")), "coords": msg.get("coords"),
                          "svg": None, "sent": 0.0, "overlay": None, "down_at": None, "held": False,
                          "hold_task": old.get("hold_task")}
        await _update_key(ws, ctx, d["keys"][ctx], force=True)
    elif kind == "disappear" and ctx:
        if key and key.get("hold_task"):
            key["hold_task"].cancel()
        d["keys"].pop(ctx, None)
    elif kind == "down" and key:
        await _down(ws, ctx, key)
    elif kind == "up" and key:
        await _up(ws, ctx, key)
    elif kind == "press" and key:                 # plugin 0.1
        await _fire(ws, ctx, key, key["settings"].get("tap"))
    return True


# ---------------------------------------------------------------- tap / hold
async def _down(ws, ctx, key):
    s = key["settings"]
    key["down_at"], key["held"] = time.monotonic(), False
    if not s.get("hold"):
        await _fire(ws, ctx, key, s.get("tap"))   # nothing to wait for: act on key down
        key["down_at"] = None
        return

    async def hold_timer():
        await asyncio.sleep(HOLD_S)
        if key.get("down_at") is not None:
            key["held"] = True
            await _fire(ws, ctx, key, s.get("hold"))
    key["hold_task"] = asyncio.create_task(hold_timer())


async def _up(ws, ctx, key):
    if key.get("hold_task"):
        key["hold_task"].cancel()
        key["hold_task"] = None
    was_down, held = key.get("down_at") is not None, key.get("held")
    key["down_at"], key["held"] = None, False
    if was_down and not held:
        await _fire(ws, ctx, key, key["settings"].get("tap"))


async def _fire(ws, ctx, key, action):
    if not action or press_cb is None:
        return
    result = await press_cb(ws, action, ctx)
    if result is None:                            # duplicate within the bridge's guard: ignored
        return
    ok, why = result
    now = time.time()
    if ok:
        key["overlay"] = ("flash", now + FLASH_S)
    else:
        key["overlay"] = ("fail:" + why, now + FAIL_S)
        state["failure"] = (why, now + ALERT_FAIL_S)
    await _update_key(ws, ctx, key, force=True)
    await _redraw()                               # the Alerts key, wherever it is


# ---------------------------------------------------------------- faces
def _face(key, now):
    base = faces.render(key["settings"], state["latest"], cx, now, state["failure"])
    ov = key.get("overlay")
    if ov and now < ov[1]:
        if ov[0] == "flash":
            return faces.flash(base)
        why = ov[0][5:]
        return faces.flash(base, faces.AMBER if why == "dry run" else faces.RED)
    key["overlay"] = None
    return base


async def _update_key(ws, ctx, key, force=False):
    now = time.time()
    if not force and now - key["sent"] < MIN_INTERVAL:
        return                                   # the next tick picks the change up
    svg = _face(key, now)
    if svg == key["svg"]:
        return
    if await _send(ws, {"deck": "face", "ctx": ctx, "svg": svg}):
        key["svg"], key["sent"] = svg, now


async def update(latest):
    """Called for every message the bridge broadcasts."""
    state["latest"] = latest
    if "frame" in latest:
        cx.observe(latest["frame"], time.time())
    await _redraw()


async def _redraw():
    for ws, d in list(decks.items()):
        for ctx, key in list(d["keys"].items()):
            await _update_key(ws, ctx, key)


async def ticker():
    """Blinks and press feedback need redraws even when no frames arrive (replay freeze, menus)."""
    while True:
        await asyncio.sleep(TICK_S)
        if decks:
            await _redraw()
