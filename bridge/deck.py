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
tap / hold can also be one of the hub's own actions ("hub:stopwatch.toggle", timers.py). A stopwatch key (tap =
start / stop, hold = reset; both act on the stopwatch the key shows) starts and stops on key down, so the time is exact, and resets after RESET_HOLD_S.

SC Icon keys (plugin 0.5+) show the user's own two images instead of a face we draw:
  mode    "field": state follows an on/off field (state 1 = on, or off with invert); while gear / VTOL
          moves, "transit" decides the icon ("old" keeps it, "target" shows where it's going) and
          "transit_title" is shown over it
          "toggle": state flips on every successful tap; holding flips it without pressing (resync)
  field   the on/off field (faces.field_on), invert "1" swaps the states
  tap / hold  as for SC Key (in toggle mode hold is the resync)
  toggled the toggle state, saved by the plugin so it survives restarts

Protocol v3 (JSON over the MFD websocket, ws://127.0.0.1:8765):
  plugin -> bridge  {"hello": "streamdeck", "v": 2, "plugin": "0.3.0"}
  bridge -> plugin  {"hello": "bridge", "v": 2, "bridge": "0.3.0"}   (v = the plugin's version if older)
  plugin -> bridge  {"deck": "appear", "ctx": id, "settings": {...}, "coords": {...}, "kind": "key" | "icon"}
  plugin -> bridge  {"deck": "disappear", "ctx": id}
  plugin -> bridge  {"deck": "down" | "up", "ctx": id}
  bridge -> plugin  {"deck": "face", "ctx": id, "svg": "<svg ...>"}          (SC Key)
  bridge -> plugin  {"deck": "situation", "situation": "flight" | "foot" | "gunner" | null}
                    where the player is, for automatic pages (sent on change and after hello; older
                    plugins ignore it)
  bridge -> plugin  {"deck": "state", "ctx": id, "state": n, "title": ""}  (SC Icon, v3;
                    title = text to show over the icon while gear / VTOL moves, "" = the user's own title)
  settings panel -> bridge  {"catalog": 1}   ->  {"catalog": {"fields", "styles", "actions", "keynames", "hold_s"}}
v2 (plugin 0.2-0.4): no "kind", no "state" - every key is an SC Key.
v1 (plugin 0.1): {"deck": "press", "ctx": id} = a tap; old "face"/"press" settings map to field/tap.
Deck clients never get raw telemetry frames.
"""
import asyncio
import json
import time

import faces
from timers import Timers, style_target

PROTO = 3
BRIDGE_VERSION = "?"           # set by bridge.py
MIN_INTERVAL = 0.15            # seconds between faces for one key (~7 Hz max)
HOLD_S = 0.45                  # press longer than this = hold
RESET_HOLD_S = 0.8             # ... but resetting the stopwatch takes a longer one
FLASH_S = 0.18                 # success flash
FAIL_S = 0.5                   # red border on the pressed key
ALERT_FAIL_S = 2.5             # how long the Alerts key shows why a press failed
TICK_S = 0.1                   # redraw check for blinks / overlays

DEFAULTS = {"field": "gear", "style": "", "label": "", "hint": "", "tap": "v_toggle_landing_system", "hold": ""}
ICON_DEFAULTS = {"mode": "field", "field": "gear", "invert": "", "tap": "v_toggle_landing_system", "hold": "",
                 "toggled": 0, "transit": "old", "transit_title": ""}

decks = {}                     # ws -> {"keys": {ctx: key}, "plugin": str, "v": int}
cx = faces.Context()
state = {"latest": {"status": "starting"}, "failure": None,    # failure: (why, until) for the Alerts key
         "situation": None, "candidate": (None, 0.0)}          # automatic pages: settled / new situation
SITUATION_SETTLE_S = 1.5       # a new situation must hold this long (a turret seat reads "pilot" for ~1 s)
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


def normalise_icon(settings):
    s = dict(settings or {})
    out = {k: s.get(k, v) for k, v in ICON_DEFAULTS.items()}
    out["mode"] = "toggle" if out["mode"] == "toggle" else "field"
    out["toggled"] = 1 if str(out["toggled"]) in ("1", "true", "True") else 0
    out["invert"] = "1" if str(out["invert"]) in ("1", "true", "True") else ""
    out["transit"] = "target" if out["transit"] == "target" else "old"
    out["transit_title"] = str(out["transit_title"] or "")[:12]
    return out


def _toggle_icon(key):
    return key.get("kind") == "icon" and key["settings"]["mode"] == "toggle"


def _is_icon(key):
    return key.get("kind") == "icon"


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
    await _send(ws, {"deck": "situation", "situation": state["situation"]})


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
        kind = "icon" if msg.get("kind") == "icon" else "key"
        settings = normalise(msg.get("settings")) if kind == "key" else normalise_icon(msg.get("settings"))
        d["keys"][ctx] = {"settings": settings, "coords": msg.get("coords"), "kind": kind,
                          "svg": None, "sent": 0.0, "overlay": None, "down_at": None, "held": False,
                          "hold_task": old.get("hold_task"), "state": None}
        new, was = d["keys"][ctx], old.get("settings")
        if (was and kind == "key" and settings["field"] in Timers.STOPWATCHES and press_cb is not None
                and (was.get("field"), was.get("style")) != (settings["field"], settings["style"])):
            await press_cb(ws, _own_stopwatch(new, "hub:stopwatch.target"), ctx)   # set up differently while it runs
        await _update_key(ws, ctx, new, force=True)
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
    if not s.get("hold") and not _toggle_icon(key):
        await _fire(ws, ctx, key, s.get("tap"))   # nothing to wait for: act on key down
        key["down_at"] = None
        return

    reset = s.get("hold") == "hub:stopwatch.reset" and not _toggle_icon(key)
    key["tapped"] = reset and s.get("tap") == "hub:stopwatch.toggle"
    if key["tapped"]:                             # safe to do before knowing it's a hold: the reset stops it anyway
        await _fire(ws, ctx, key, s.get("tap"))

    async def hold_timer():
        await asyncio.sleep(RESET_HOLD_S if reset else HOLD_S)
        if key.get("down_at") is not None:
            key["held"] = True
            if _toggle_icon(key):                 # resync: flip the icon, press nothing
                await _flip(ws, ctx, key)
            else:
                await _fire(ws, ctx, key, s.get("hold"))
    key["hold_task"] = asyncio.create_task(hold_timer())


async def _up(ws, ctx, key):
    if key.get("hold_task"):
        key["hold_task"].cancel()
        key["hold_task"] = None
    was_down, held = key.get("down_at") is not None, key.get("held")
    key["down_at"], key["held"] = None, False
    if was_down and not held and not key.get("tapped"):
        await _fire(ws, ctx, key, key["settings"].get("tap"))


def _own_stopwatch(key, action):
    """Start / stop and reset act on the stopwatch the key shows (the first one on any other key). Starting it also
    sets it to count up or down, as the key's style says."""
    s = key["settings"]
    if not action.startswith("hub:stopwatch.") or s.get("field") not in Timers.STOPWATCHES:
        return action
    action = action.replace("stopwatch", s["field"], 1)
    return f"{action}@{style_target(s.get('style'))}" if action.endswith((".toggle", ".target")) else action


async def _fire(ws, ctx, key, action):
    if not action or press_cb is None:
        return
    result = await press_cb(ws, _own_stopwatch(key, action), ctx)
    if result is None:                            # duplicate within the bridge's guard: ignored
        return
    ok, why = result
    if _toggle_icon(key) and action == key["settings"].get("tap") and (ok or why == "dry run"):
        await _flip(ws, ctx, key)                 # demo mode flips too, so the icons can be tried out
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


async def _flip(ws, ctx, key):
    key["settings"]["toggled"] ^= 1
    await _update_icon(ws, ctx, key, force=True)


async def _update_icon(ws, ctx, key, force=False):
    s = key["settings"]
    title = ""
    if s["mode"] == "toggle":
        new = s["toggled"]
    else:
        on, moving, target = faces.field_state(s["field"], state["latest"], cx)
        if on is None:
            return                                # no telemetry: keep showing the last state
        inv = 1 if s["invert"] else 0
        if moving:                                # gear / VTOL in transit
            if s["transit"] == "target" or key["state"] is None:
                new = int(bool(target)) ^ inv     # show where it's going
            else:
                new = key["state"]                # keep the icon it had until it arrives
            title = s["transit_title"]
        else:
            new = int(on) ^ inv
    if new == key["state"] and title == key.get("title", "") and not force:
        return
    if await _send(ws, {"deck": "state", "ctx": ctx, "state": new, "title": title}):
        key["state"], key["title"] = new, title


async def _update_key(ws, ctx, key, force=False):
    if _is_icon(key):
        await _update_icon(ws, ctx, key, force and key["state"] is None)   # only resend what changed
        return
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


async def _track_situation():
    """Tell the decks when the player's situation settles on something new (sit down, stand up...)."""
    now = time.time()
    sit = faces.situation(state["latest"])
    if sit != state["candidate"][0]:
        state["candidate"] = (sit, now)
        return
    if sit == state["situation"] or now - state["candidate"][1] < SITUATION_SETTLE_S:
        return
    state["situation"] = sit
    if sit:
        log(f"situation: {sit}")
    for ws in list(decks):
        await _send(ws, {"deck": "situation", "situation": sit})


async def _redraw():
    await _track_situation()
    for ws, d in list(decks.items()):
        for ctx, key in list(d["keys"].items()):
            try:
                await _update_key(ws, ctx, key)
            except Exception as e:                # one bad key must not stop every other key updating
                if not key.get("failed"):
                    key["failed"] = True
                    log(f"key {key.get('kind')} {key.get('settings')} can't be drawn: {type(e).__name__}: {e}")


async def ticker():
    """Blinks and press feedback need redraws even when no frames arrive (replay freeze, menus)."""
    while True:
        await asyncio.sleep(TICK_S)
        if decks:
            await _redraw()
