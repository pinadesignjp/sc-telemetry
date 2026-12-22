"""SC telemetry bridge (Stream Deck clients: deck.py + faces.py; MFD pages: raw frames).

Reads Star Citizen's local telemetry stream (gRPC) and hands every frame to the MFD pages
over a websocket as JSON. Pages send {"press": "<action name>"}; v2 presses the action's
keyboard key into Star Citizen (only while SC is the window in front) and answers
{"ack": action, "ok": bool, "why": "..."}. Keys come from SC's defaults, overridden by your
actionmaps.xml (see keys.py). --dry-run logs presses without sending anything.

Setup, once:
    py -m pip install grpcio websockets
Landing callouts and warnings are spoken by the bridge (radar.py + callouts.py + audio.py, sounds from
../mfd/callouts); pages get the height, the warning and the mute state in a "hub" section of every message
and toggle mute with {"op": "toggle", "var": "hub.callout.muted"}. --no-voice leaves the voice to the pages.
Run (from this folder):
    py bridge.py                 real game, 127.0.0.1:2942
The MFD panel is also served over http on the same port: http://127.0.0.1:8765/mfd/
(the page then finds its websocket by itself; ../mfd next to this folder).
    py bridge.py --fake          synthetic frames, no game needed (for testing pages)
Options:
    --game 127.0.0.1:2942        where the game's telemetry server is
    --port 8765                  websocket port the pages connect to (ws://127.0.0.1:8765)
    --schema FILE                use this telemetry schema (a descriptor set, e.g. from schema.py) instead of
                                 reading it from the game's StarCitizen.exe (the default; see schema.py)
    --channel LIVE               which install's actionmaps.xml to read (LIVE / PTU)
    --sc-dir PATH                Star Citizen install folder, if not the default
                                 (C:\\Program Files\\Roberts Space Industries\\StarCitizen)
    --actionmaps PATH            or point at an actionmaps.xml directly
    --dry-run                    log key presses, don't send them
    --record FILE                also write frames to FILE (JSON lines, 5 per second, aUEC balance and
                                 player name removed)
    --replay FILE                play a recording instead of the game (for working on pages without SC)
    --speed N                    replay speed (default 1 = real time); --start SECONDS to skip ahead
    --loop N                     replay only N seconds from --start, over and over (photo mode)
    --freeze                     hold the single frame at --start (still photo mode)
    --no-voice                   don't speak callouts/warnings here (pages play their own, as before)
    --no-deck                    Stream Deck module off: our Stream Deck plugin is turned away (for players who
                                 use another Stream Deck plugin, e.g. the official one)
    --passphrase TEXT            Star Citizen 5.0's telemetry passphrase (Options > FOIP > Game Telemetry
                                 Passphrase). Or set SC_TELEMETRY_PASSPHRASE. Never logged or recorded.
    --allow-origin ORIGIN        also accept connections from this browser Origin (repeatable; "*" = any).
                                 By default only native programs and file:// pages may connect.
    --direct-buttons             read the MFD units here and send their buttons to the pages (hidpads.py), for
                                 units with more than the browser's 32 buttons (WinWing MFDs)
Stop with Ctrl+C.

The SC Telemetry app (app.py) runs this same bridge inside its window: it calls
parse_args() and run(), reads hub{} for its status lights and adds itself to log_sinks.
"""
import argparse
import asyncio
import json
import math
import os
import sys
import threading
import time

import audio
import callouts
import deck
import hidpads
import keys
import schema
import sounds
import timers
import winsys
from radar import RadarTracker

try:
    from websockets.asyncio.server import serve          # websockets 13+
    from websockets.datastructures import Headers
    from websockets.http11 import Response
    SERVES_PAGES = True
except ImportError:                                       # older websockets: websocket only, no page serving
    from websockets import serve
    SERVES_PAGES = False

VERSION = "0.8.2-test.1"

clients = set()
panels = set()                     # Stream Deck settings panels (catalog only, no frames)
turned_away = set()                # Stream Deck plugins closed because the module is off (no disconnect line)
config = {"dry": False, "binds": {}, "passphrase": "", "deck": True, "deck_refused": False}
press_lock = None                  # asyncio.Lock, made in run(): one keypress sequence at a time
recorder = {"file": None, "last": 0.0, "every": 0.2, "n": 0}
last_press = {}                    # action -> time; the same action twice within DEDUPE_S counts once
DEDUPE_S = 0.25                    # (two open panel pages would otherwise both send every Cougar press)
latest = {"status": "starting"}        # last message sent, so a page that connects late gets it at once
stats = {"frames": 0, "since": time.time(), "total": 0}
# what the app shows: running, mode (game / demo / replay), game (no-game / connected / live),
# fps, pages, decks, recording (file or None), error (why the bridge couldn't start),
# auth (5.0: None = fine / not asked, "missing" = the game wants a passphrase, "wrong" = it refused ours),
# quiet (5.0: connected and the passphrase accepted, but no frames for QUIET_S - usually Game Telemetry off in SC)
hub = {"running": False, "mode": None, "game": None, "fps": 0.0, "pages": 0, "decks": 0,
       "recording": None, "error": None, "auth": None, "quiet": False}
clock = timers.Timers()            # stopwatches + flight timer; the stopwatches survive the app's STOP / START
log_sinks = []                     # extra log receivers, e.g. the app's log panel: fn(line)
origins = {}                       # ws -> its Origin header, logged once we know what kind of client it is
# Who may connect, by Origin header. Browsers always send one, and any web page can open a websocket
# to 127.0.0.1, so everything else is refused. None = no header (native programs: the Stream Deck
# plugin, FFB scripts). "null" = file:// pages (the MFD panel today, the Stream Deck settings panel).
# A web page can also send "null" from a sandboxed iframe; that goes away once the app serves the
# panel over http and "null" can be dropped. --allow-origin adds more (or "*" for anything).
ALLOWED_ORIGINS = {None, "null"}
allowed_origins = set(ALLOWED_ORIGINS)
refused_logged = {}                # origin -> time last logged, so a page retrying can't flood the log
# --direct-buttons: the bridge reads the MFD units (hidpads.py) and sends their buttons to the pages
direct = {"pads": None, "loop": None, "queued": False}
def _mfd_dir():
    """The MFD pages and the default callout sounds. From source: the repo's mfd folder next to this one.
    In the release (a one-file exe that unpacks itself to a temporary folder): the mfd folder the release zip
    puts next to SC Telemetry.exe."""
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "mfd")
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mfd"))


MFD_DIR = _mfd_dir()
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".json": "application/json", ".wav": "audio/wav",
                 ".mp3": "audio/mpeg", ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


def _count():
    stats["frames"] += 1
    stats["total"] += 1


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    if sys.stdout is not None:                  # a windowed exe has no console
        try:
            print(line, flush=True)
        except Exception:
            pass
    for sink in list(log_sinks):
        try:
            sink(line)
        except Exception:
            pass


def start_recording(path):
    """Write frames to path from now on (also while running). Call on the bridge's own thread."""
    stop_recording()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    recorder.update(file=open(path, "a", encoding="utf-8"), last=0.0, n=0)
    hub["recording"] = os.path.abspath(path)
    log(f"recording frames (5/s, no aUEC) to {hub['recording']}")


def stop_recording():
    f = recorder["file"]
    if f:
        recorder["file"] = None
        f.close()
        log(f"recording closed: {recorder['n']} frames in {hub['recording']}")
    hub["recording"] = None


# ===== voice: landing callouts + warnings, spoken here once for every client =====
SETTINGS_FILE = "hub-settings.json"      # in the app's data folder: callout mute, learned radar offsets
voice = {"enabled": False, "player": None, "radar": None, "calls": None, "muted": False,
         "height": None, "warning": None, "landed": False, "gear_down": False, "path": None,
         "radar_m": None, "dropout": False, "folders": [], "no_voice": False}


def _load_settings():
    try:
        with open(voice["path"], encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_settings():
    if not voice["path"]:
        return
    d = {"callouts_muted": voice["muted"], "radar_offsets": voice["radar"].offsets if voice["radar"] else {}}
    try:
        tmp = voice["path"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, voice["path"])
    except OSError as e:
        log(f"couldn't save {voice['path']}: {e}")


def init_voice(no_voice=False):
    try:
        voice["path"] = os.path.join(winsys.data_dir(), SETTINGS_FILE)
    except OSError:
        voice["path"] = None
    d = _load_settings() if voice["path"] else {}
    offsets = {k: float(v) for k, v in (d.get("radar_offsets") or {}).items() if isinstance(v, (int, float))}
    voice.update(muted=bool(d.get("callouts_muted", False)), radar=RadarTracker(offsets=offsets),
                 height=None, warning=None, landed=False, gear_down=False, radar_m=None, dropout=False,
                 calls=None)                         # a fresh callout tracker for every run
    voice["no_voice"] = no_voice
    load_sounds()
    if offsets:
        log("radar offsets: " + ", ".join(f"{k} {v} m" for k, v in sorted(offsets.items())))


def sound_folders():
    """Your sounds first (the app's Sounds list puts them there), then the defaults next to the bridge."""
    folders = []
    try:
        folders.append(sounds.user_dir(winsys.data_dir()))
    except OSError:
        pass
    return folders + [os.path.join(MFD_DIR, "callouts")]


def load_sounds():
    """(Re)load the voice files: at start, and when the app's Sounds list changed one (no restart needed)."""
    voice["folders"] = sound_folders()
    player = audio.Player(voice["folders"], callouts.SLOTS, log=log)
    player.muted = voice["muted"]
    have = player.available()
    voice["player"] = player
    if voice["calls"] is None:
        voice["calls"] = callouts.CalloutTracker(available=have)
    else:
        voice["calls"].available = set(have)         # keep the tracker's state (mid-approach) on a reload
    yours = sum(1 for s in have if player.source.get(s) == 0 and len(voice["folders"]) > 1)
    if voice["no_voice"]:
        voice["enabled"] = False
        log("voice: off (--no-voice) - pages play their own callouts")
    elif not have:
        voice["enabled"] = False
        log(f"voice: no sounds in {voice['folders'][-1]} - pages play their own callouts")
    else:
        voice["enabled"] = True
        log(f"voice: {len(have)} sounds" + (f" ({yours} yours)" if yours else "") + f" from {voice['folders'][-1]}"
            + (" (MUTED)" if voice["muted"] else ""))


def hub_state():
    """What pages get in every message's "hub" section (names follow the protocol draft's hub.* variables)."""
    h, r = voice["height"], voice["radar_m"]
    return {"callout": {"audio": voice["enabled"], "muted": voice["muted"]},
            "height": None if h is None else round(h, 2), "warning": voice["warning"],
            "landed": voice["landed"], "gear_down": voice["gear_down"],
            "radar": None if r is None else round(r, 2), "dropout": voice["dropout"],
            "timers": clock.state(time.monotonic())}


def track_voice(frame):
    """Run radar + callouts on one frame and speak what's due."""
    if voice["radar"] is None:
        return
    now = time.monotonic()
    ro = voice["radar"].update(frame, now)
    out = voice["calls"].update(frame, ro, now)
    voice.update(height=ro.height, landed=ro.landed, gear_down=ro.gear_down, radar_m=ro.radar, dropout=ro.dropout,
                 warning="check_gear" if out.check_gear else "sink_rate" if out.sink_rate else None)
    if out.play and voice["enabled"]:
        voice["player"].play(out.play)
    if voice["radar"].offsets_changed:
        voice["radar"].offsets_changed = False
        log(f"radar offset learned: {ro.ship} {ro.offset} m")
        _save_settings()


def track_flight(frame):
    """Run the flight timer on one frame."""
    now = time.monotonic()
    event = clock.flight.update(frame, now)
    if event == "takeoff":
        log("flight timer: take-off")
    elif event:
        log(f"flight timer: {'landed' if event == 'landing' else 'ended, no landing seen,'} "
            f"after {timers.fmt(clock.flight.elapsed(now))}")


TIMER_WAIT_S = 3.0               # a countdown's voice waits this long for a callout / warning to finish


async def timer_loop():
    """Speak when a countdown reaches zero. Runs without the game, so it can't hang on frames."""
    say_by = None                                         # zero reached, still to be said: no later than this
    while True:
        await asyncio.sleep(0.1)
        now = time.monotonic()
        for name in clock.due(now):
            log(f"{name}: countdown at zero")
            say_by = now + TIMER_WAIT_S
        player = voice["player"]
        if say_by is not None and (now > say_by or not player.busy()):
            say_by = None
            if voice["enabled"]:
                player.play(callouts.TIMER_DONE)          # no sound for it, or muted: stays silent


async def push_hub():
    """Send pages the hub section right away (a press changed something), even with no frames coming in."""
    data = json.dumps({"hub": hub_state()}, separators=(",", ":"))
    for ws in list(clients):
        try:
            await ws.send(data)
        except Exception:
            pass


def pads_message():
    return json.dumps({"op": "pads", "pads": direct["pads"].snapshot()}, separators=(",", ":"))


def pads_changed():
    """From a reader thread: send the pages the button states, once per burst of changes."""
    loop = direct["loop"]
    if loop is None or direct["queued"]:
        return
    direct["queued"] = True
    try:
        loop.call_soon_threadsafe(lambda: asyncio.ensure_future(push_pads()))
    except RuntimeError:                                 # loop closed: the bridge is stopping
        direct["queued"] = False


async def push_pads():
    direct["queued"] = False
    if direct["pads"] is None:
        return
    data = pads_message()
    for ws in list(clients):
        try:
            await ws.send(data)
        except Exception:
            pass


async def set_muted(muted):
    voice["muted"] = voice["player"].muted = bool(muted)
    _save_settings()
    log("callouts " + ("muted" if muted else "on"))
    if not muted and voice["enabled"]:                   # spoken confirmation, or the lowest callout as a sound check
        have = voice["player"].available()
        hs = [h for h in callouts.CALLOUTS if str(h) in have]
        check = callouts.CALLOUTS_ON if callouts.CALLOUTS_ON in have else (str(min(hs)) if hs else None)
        if check:
            voice["player"].play(check, test=True)
    await push_hub()


async def hub_op(ws, msg):
    """The first protocol ops (see the protocol draft): set / toggle the callout mute; save a cockpit window's
    screens from the page's adjust mode."""
    op, var = msg.get("op"), msg.get("var")
    if op == "layout.save":
        err = save_layout_window(msg.get("window"), msg.get("screens"), msg.get("fit"))
        reply = {"op": "error", "id": msg.get("id"), "err": err} if err else {"op": "ack", "id": msg.get("id"), "ok": True}
    elif var != "hub.callout.muted" or op not in ("set", "toggle"):
        reply = {"op": "error", "id": msg.get("id"), "err": "unknown_var" if op in ("set", "toggle") else "unknown_op"}
    else:
        await set_muted(not voice["muted"] if op == "toggle" else bool(msg.get("value")))
        reply = {"op": "ack", "id": msg.get("id"), "ok": True}
    try:
        await ws.send(json.dumps(reply))
    except Exception:
        pass


async def broadcast(message):
    global latest
    if "frame" in message:
        try:
            track_voice(message["frame"])
        except Exception as e:                           # the voice must never stop the frames
            log(f"voice: {type(e).__name__}: {e}")
        try:
            track_flight(message["frame"])
        except Exception as e:                           # nor may the timer
            log(f"flight timer: {type(e).__name__}: {e}")
    else:
        voice.update(height=None, warning=None, radar_m=None, dropout=False)
    message["hub"] = hub_state()
    latest = message
    hub["game"] = message.get("status")
    if clients:
        data = json.dumps(message, separators=(",", ":"))
        dead = []
        for ws in clients:
            try:
                await ws.send(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            clients.discard(ws)
    if config["deck"]:
        await deck.update(message)          # Stream Decks get rendered key faces, not frames


def origin_of(ws):
    """The Origin header the client sent (None = no header, as native programs send).

    Browsers always send one; any web page can open a websocket to 127.0.0.1, so this is
    what a future allow-list will check. websockets 13+ keeps it in ws.request, older in
    ws.request_headers."""
    req = getattr(ws, "request", None)
    headers = getattr(req, "headers", None) or getattr(ws, "request_headers", None)
    try:
        return headers.get("Origin") if headers is not None else None
    except Exception:
        return "?"


def log_origin(ws, kind):
    """Log the client's Origin once, with what it turned out to be."""
    if ws in origins:
        log(f"{kind} origin: {origins.pop(ws)!r}")


async def announce_page(ws):
    """Log an MFD page once it's clearly one: Stream Deck plugins and settings panels say hello first."""
    await asyncio.sleep(1.0)
    if ws in clients:
        log(f"page connected ({len(clients)} open)")
        log_origin(ws, "page")


def _http(status, reason, body=b"", ctype="text/plain; charset=utf-8", extra=()):
    headers = Headers([("Content-Type", ctype), ("Content-Length", str(len(body))),
                       ("Cache-Control", "no-store"), *extra])
    return Response(status, reason, headers, body)


def serve_page(connection, request):
    """Plain http requests on the websocket port: serve the MFD panel from ../mfd.

    Websocket upgrades pass through untouched (return None). Only files inside the mfd folder are
    served; anything else is 404. /mfd/ is the live panel; / and /mfd redirect there. /mfd/layout.json is the
    cockpit layout (serve_layout)."""
    if "websocket" in request.headers.get("Upgrade", "").lower():
        return None
    path, _, query = request.path.split("#", 1)[0].partition("?")
    if path == "/mfd/layout.json":                       # the cockpit layout (not a file in the mfd folder)
        return serve_layout(query)
    if path in ("/", "/mfd"):
        return _http(302, "Found", extra=[("Location", "/mfd/")])
    if not path.startswith("/mfd/"):
        return _http(404, "Not Found", b"not found\n")
    rel = path[len("/mfd/"):] or "mfd-live.html"
    from urllib.parse import unquote
    full = os.path.normpath(os.path.join(MFD_DIR, unquote(rel)))
    if not full.startswith(MFD_DIR + os.sep) or not os.path.isfile(full):
        return _http(404, "Not Found", b"not found\n")
    try:
        with open(full, "rb") as f:
            body = f.read()
    except OSError:
        return _http(404, "Not Found", b"not found\n")
    return _http(200, "OK", body, CONTENT_TYPES.get(os.path.splitext(full)[1].lower(), "application/octet-stream"))


# ===== cockpit layout: which MFD screens each panel window shows =====
# A window is one kiosk browser window on one display; it holds one or more square MFD screens. The page opens as
# /mfd/?window=<id> and fetches /mfd/layout.json?window=<id>. Positions are physical pixels of the display; a screen
# without x / y / size is fitted to the window. "info": true shows the link / last-presses box (in the bezel gap here).
LAYOUT_FILE = "cockpit-layout.json"      # in the app's data folder; missing = DEFAULT_LAYOUT
DEFAULT_LAYOUT = {"windows": [
    {"id": "cockpit", "name": "Two MFDs on a 1920x720 display (Cougars)", "info": True, "screens": [
        {"id": "L", "set": "systems", "home": "PWR", "x": 30, "y": 0, "size": 720, "device": "b351"},
        {"id": "R", "set": "flight", "home": "FLT", "x": 1170, "y": 0, "size": 720, "device": "b352"}]}]}
layout_logged = {"err": None}             # last layout file problem logged (so a page reloading can't flood the log)
layout_lock = threading.Lock()            # the app (Setup) and the bridge (adjust mode saves) both write the file


def layout_path():
    try:
        return os.path.join(winsys.data_dir(), LAYOUT_FILE)
    except OSError:
        return None


def load_layout():
    """The cockpit layout: the file if it's there and readable, else the built-in default. (layout, problem)."""
    path = layout_path()
    if not path or not os.path.isfile(path):
        return DEFAULT_LAYOUT, None
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict) or not isinstance(d.get("windows"), list):
            raise ValueError('needs {"windows": [...]}')
        return d, None
    except (OSError, ValueError) as e:
        return DEFAULT_LAYOUT, f"{LAYOUT_FILE} not usable ({e}) - using the default layout"


def serve_layout(query):
    """GET /mfd/layout.json?window=<id>: that window, or every window without ?window."""
    from urllib.parse import parse_qs
    layout, problem = load_layout()
    if problem and problem != layout_logged["err"]:
        log(problem)
    layout_logged["err"] = problem
    wid = (parse_qs(query).get("window") or [None])[0]
    if wid is None:
        body = {"windows": layout["windows"], "problem": problem}
    else:
        win = next((w for w in layout["windows"] if isinstance(w, dict) and w.get("id") == wid), None)
        if win is None:
            known = ", ".join(str(w.get("id")) for w in layout["windows"] if isinstance(w, dict))
            body = {"error": f'no window "{wid}" in the cockpit layout (there is: {known or "none"})', "problem": problem}
            return _http(404, "Not Found", json.dumps(body).encode(), CONTENT_TYPES[".json"])
        body = {"window": win, "problem": problem}
    return _http(200, "OK", json.dumps(body).encode(), CONTENT_TYPES[".json"])


def _num(v, lo, hi, integer=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi) or v != v:
        raise ValueError
    return int(round(v)) if integer else float(v)


def clean_screen(d):
    """One screen from the page, checked field by field. Unknown fields are dropped."""
    if not isinstance(d, dict):
        raise ValueError("a screen must be an object")
    sid, sset = d.get("id"), d.get("set")
    if not isinstance(sid, str) or not 0 < len(sid) <= 40:
        raise ValueError("screen id")
    if sset not in ("systems", "flight"):
        raise ValueError(f"screen {sid}: set must be systems or flight")
    out = {"id": sid, "set": sset}
    try:
        if isinstance(d.get("home"), str) and len(d["home"]) <= 10:
            out["home"] = d["home"]
        if all(k in d for k in ("x", "y", "size")):             # no position = fitted to the window
            out.update(x=_num(d["x"], -20000, 20000, True), y=_num(d["y"], -20000, 20000, True),
                       size=_num(d["size"], 50, 10000, True))
        if d.get("device") is not None:
            if not isinstance(d["device"], str) or len(d["device"]) > 200:
                raise ValueError
            out["device"] = d["device"]
        if d.get("pad") is not None:
            out["pad"] = _num(d["pad"], 0, 63, True)
        if d.get("map") is not None:
            m = d["map"]
            if not isinstance(m, list) or len(m) != 20 or len(set(m)) != 20:
                raise ValueError
            out["map"] = [_num(b, 0, 127, True) for b in m]
        if d.get("rockers") is not None:                        # the four corner rockers / dials, up and down
            r = d["rockers"]
            if not isinstance(r, list) or len(r) != 8:
                raise ValueError
            r = [None if b is None else _num(b, 0, 255, True) for b in r]
            taken = [b for b in r if b is not None]
            if len(set(taken)) != len(taken):
                raise ValueError
            if taken:
                out["rockers"] = r
        if d.get("bezel") is not None:
            b = d["bezel"]
            if not isinstance(b, dict):
                raise ValueError
            out["bezel"] = {"inset": round(_num(b.get("inset"), 0.0, 0.3), 4), "spread": round(_num(b.get("spread"), 0.2, 0.98), 4)}
    except ValueError:
        raise ValueError(f"screen {sid}: a value is out of range")
    return out


def update_layout(change):
    """Read the layout file (or the default), let change(layout) edit a copy, write it back atomically.
    Returns an error text, or None. Refuses when the file doesn't parse: someone may be editing it by hand."""
    path = layout_path()
    if not path:
        return "no data folder"
    with layout_lock:
        layout, problem = load_layout()
        if problem:
            return f"{LAYOUT_FILE} is not usable - fix or delete it first"
        layout = json.loads(json.dumps(layout))    # a copy (the default must stay untouched)
        err = change(layout)
        if err:
            return err
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(layout, f, indent=2)
            os.replace(tmp, path)
        except OSError as e:
            return f"couldn't write {LAYOUT_FILE}: {e}"
    return None


FIT_V, FIT_H = ("middle", "bottom", "top"), ("spread", "together", "left", "right")
FIT_DEFAULT = {"v": "middle", "h": "spread", "scale": 1.0}


def clean_fit(f):
    """Where a window's fitted screens sit (adjust mode V / H / PgUp / PgDn). None = leave the window's as it is."""
    if f is None:
        return None
    if not isinstance(f, dict) or f.get("v", "middle") not in FIT_V or f.get("h", "spread") not in FIT_H:
        raise ValueError("fit: unknown value")
    try:
        scale = round(_num(f.get("scale", 1.0), 0.2, 1.0), 3)
    except ValueError:
        raise ValueError("fit: scale out of range")
    return {"v": f.get("v", "middle"), "h": f.get("h", "spread"), "scale": scale}


def save_layout_window(wid, screens, fit=None):
    """Replace one window's screens (and where its fitted screens sit, when given) in the layout file. Other
    windows and the window's other fields stay. Returns an error text, or None."""
    if not isinstance(wid, str) or not 0 < len(wid) <= 40:
        return "window id missing"
    if not isinstance(screens, list) or not 0 < len(screens) <= 8:
        return "screens missing"
    try:
        clean = [clean_screen(x) for x in screens]
        fit = clean_fit(fit)
    except ValueError as e:
        return str(e)
    if len({x["id"] for x in clean}) != len(clean):
        return "two screens have the same id"

    def change(layout):
        win = next((w for w in layout["windows"] if isinstance(w, dict) and w.get("id") == wid), None)
        if win is None:
            win = {"id": wid}
            layout["windows"].append(win)
        win["screens"] = clean
        if fit == FIT_DEFAULT:
            win.pop("fit", None)
        elif fit is not None:
            win["fit"] = fit
    err = update_layout(change)
    if not err:
        log(f"cockpit layout: saved window {wid} ({len(clean)} screen(s))")
    return err


def origin_allowed(origin):
    return "*" in allowed_origins or origin in allowed_origins


async def page_handler(ws, *_):
    origin = origin_of(ws)
    if not origin_allowed(origin):
        now = time.monotonic()
        if now - refused_logged.get(origin, -999) > 60:
            refused_logged[origin] = now
            log(f"refused origin: {origin!r} (not a known client; --allow-origin to permit it)")
        try:
            await ws.close(code=1008, reason="origin not allowed")
        except Exception:
            pass
        return
    clients.add(ws)
    origins[ws] = origin
    asyncio.ensure_future(announce_page(ws))
    try:
        await ws.send(json.dumps(latest))
        if direct["pads"] is not None:                 # direct MFD buttons: the units known so far
            await ws.send(pads_message())
        await page_messages(ws)
    except Exception:
        pass                                   # page closed/reloaded abruptly: nothing to report
    finally:
        origins.pop(ws, None)
        if deck.is_deck(ws):
            deck.remove(ws)
        elif ws in panels:
            panels.discard(ws)
        elif ws in turned_away:                  # a Stream Deck plugin sent away (module off): said once already
            turned_away.discard(ws)
            clients.discard(ws)
        else:
            clients.discard(ws)
            log(f"page disconnected ({len(clients)} open)")


async def page_messages(ws):
    async for raw in ws:
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        if "op" in msg:                                  # protocol ops (first: callout mute)
            await hub_op(ws, msg)
            continue
        if not config["deck"] and (msg.get("hello") == "streamdeck" or "catalog" in msg or "deck" in msg):
            clients.discard(ws)                          # Stream Deck module off: turn the plugin away
            if not config["deck_refused"]:
                log("our Stream Deck plugin tried to connect - the Stream Deck module is off (app: Stream Deck > "
                    "Turn on), so it was turned away")
                config["deck_refused"] = True
            turned_away.add(ws)
            await ws.close(1008, "stream deck module off")
            return
        if msg.get("hello") == "streamdeck":             # a Stream Deck plugin, not an MFD page
            clients.discard(ws)
            log_origin(ws, "stream deck plugin")
            await deck.hello(ws, msg)
        elif "catalog" in msg:                           # the Stream Deck settings panel asking what exists
            clients.discard(ws)                          # (it doesn't want telemetry frames)
            panels.add(ws)
            log_origin(ws, "settings panel")
            await deck.catalog(ws)
        else:
            try:
                handled = await deck.message(ws, msg)
            except Exception as e:                       # one bad key must not drop the whole deck
                log(f"stream deck message failed ({msg.get('deck')}, settings {msg.get('settings')}): "
                    f"{type(e).__name__}: {e}")
                continue
            if handled:
                continue
        if "press" in msg:
            await handle_press(ws, str(msg["press"]), msg.get("ctx"))


# the telemetry schema in use, read from the game (schema.py); exe = the game it came from, until the game goes away
game_schema = {"schema": None, "said": None, "exe": None}


def get_schema(args):
    """The game's telemetry schema: --schema FILE, or read from the StarCitizen.exe that is running (else the one
    in the Settings channel's folder), cached per game build. None if there's none to be had (logged once)."""
    if getattr(args, "schema", None):
        try:
            with open(args.schema, "rb") as f:
                sch = schema.Schema(f.read(), source=args.schema)
        except Exception as e:
            return _schema_problem(f"can't use --schema {args.schema} ({e})")
        return sch
    exe = game_schema["exe"]                     # found once per game session (asking Windows takes a moment)
    if not exe:
        exe = winsys.running_exe("StarCitizen.exe") or schema.game_exe(args.sc_dir or keys.SC_DIR_DEFAULT,
                                                                         args.channel)
        game_schema["exe"] = exe
    cur = game_schema["schema"]
    if cur is not None and cur.source == exe and _same_build(cur, exe):
        return cur
    reasons = []
    sch = schema.load(exe, os.path.join(winsys.data_dir(), "schema"), log=reasons.append)
    for r in reasons:
        if r.startswith("telemetry schema read from"):
            log(r)
    if sch is None:
        return _schema_problem("; ".join(reasons) or f"no telemetry schema in {exe}")
    sch.stat = _stat(exe)
    game_schema.update(schema=sch, said=None)
    return sch


def _stat(path):
    try:
        st = os.stat(path)
        return st.st_size, int(st.st_mtime)
    except OSError:
        return None


def _same_build(sch, exe):
    return getattr(sch, "stat", None) == _stat(exe)


def _schema_problem(why):
    if game_schema["said"] != why:
        log(why)
        game_schema["said"] = why
    return None


PRIVATE_FIELDS = {"uec_balance", "player_name"}     # actor.state fields never written to a recording


def record(frame):
    """Append a frame to the recording (throttled), without the aUEC balance or the player's name (recordings
    get shared for bug reports)."""
    f = recorder["file"]
    now = time.time()
    has_events = bool(frame.get("events"))          # seat/spawn events live in a single frame: never skip those
    if not f or (now - recorder["last"] < recorder["every"] and not has_events):
        return
    recorder["last"] = now
    state = frame.get("actor", {}).get("state", {})
    if PRIVATE_FIELDS & state.keys():
        frame = json.loads(json.dumps(frame))
        for k in PRIVATE_FIELDS:
            frame["actor"]["state"].pop(k, None)
    f.write(json.dumps({"t": round(now, 2), "frame": frame}, separators=(",", ":")) + "\n")
    recorder["n"] += 1
    if recorder["n"] % 25 == 0:
        f.flush()


async def handle_press(ws, action, ctx=None):
    now = time.monotonic()
    if now - last_press.get(action, 0) < DEDUPE_S:
        log(f"press {action}: duplicate within {int(DEDUPE_S * 1000)} ms, ignored")
        return None
    last_press[action] = now
    if action.startswith("hub:"):                 # the hub's own (timers): no key involved, so demo / replay too
        why = clock.action(action, now)
        ok, bind = why is not None, None
        why = why or "unknown action"
        await push_hub()
    elif action.startswith("key:"):               # custom keys from the Stream Deck settings panel
        bind = keys.custom_bind(action)
        if bind is None:
            log(f"press {action}: those keys don't parse")
            return False, "bad keys"
    else:
        bind = config["binds"].get(action)
    if action.startswith("hub:"):
        pass                                      # done above
    elif config["dry"]:
        ok, why = False, "dry run"
    elif not bind:
        ok, why = False, "unknown action"
    else:
        async with press_lock:
            ok, why = await asyncio.to_thread(keys.press, bind)
    log(f"press {action}: {why}")
    try:
        reply = {"ack": action, "ok": ok, "why": why}
        if ctx is not None:
            reply["ctx"] = ctx                   # Stream Deck: which key to show OK / alert on
        await ws.send(json.dumps(reply))
    except Exception:
        pass
    return ok, why


# Friendlier names and a category for the picker. Anything not listed (e.g. a rebind from
# actionmaps.xml) gets a tidied name and a category guessed from its id.
ACTION_NAMES = {
    "v_power_toggle": "Power on / off (all)", "v_power_toggle_thrusters": "Engines power on / off",
    "v_power_toggle_shields": "Shields power on / off", "v_power_toggle_weapons": "Weapons power on / off",
    "v_engineering_assignment_engine_increase": "Engines power +", "v_engineering_assignment_engine_decrease": "Engines power -",
    "v_engineering_assignment_engine_max": "Engines power max", "v_engineering_assignment_shields_increase": "Shields power +",
    "v_engineering_assignment_shields_decrease": "Shields power -", "v_engineering_assignment_shields_max": "Shields power max",
    "v_engineering_assignment_weapons_increase": "Weapons power +", "v_engineering_assignment_weapons_decrease": "Weapons power -",
    "v_engineering_assignment_weapons_max": "Weapons power max", "v_engineering_assignment_reset": "Power reset",
    "v_weapon_countermeasure_decoy_launch": "Launch decoy", "v_weapon_countermeasure_noise_launch": "Launch noise",
    "v_weapon_gimbals_state_toggle": "Gimbal lock", "v_ifcs_vector_decoupling_toggle": "Coupled / decoupled",
    "v_ifcs_gravity_compensation_toggle": "Gravity compensation", "v_ifcs_speed_limiter_toggle": "Speed limiter",
    "v_flightready": "Flight ready", "v_lights": "Lights", "v_ifcs_proximity_assist_toggle": "Proximity assist",
    "v_vtol_toggle": "VTOL", "v_toggle_landing_system": "Landing gear", "v_ifcs_toggle_esp": "ESP",
    "v_ifcs_gsafe_on": "G-safe on", "v_ifcs_gsafe_off": "G-safe off", "v_ifcs_throttle_swap_mode": "Throttle mode swap",
    "v_ifcs_stability_toggle": "Stability assist", "v_ifcs_wind_compensation_toggle": "Wind compensation",
}


def action_category(a):
    if "power" in a or "engineering" in a:
        return "Power"
    if "weapon" in a or "countermeasure" in a or "missile" in a:
        return "Weapons"
    if a.startswith("v_"):
        return "Flight"
    if a.startswith("pl_") or a.startswith("player"):
        return "On foot"
    return "Other"


def action_catalog(binds):
    """Game actions the Stream Deck settings panel can offer, with their current keyboard bind."""
    out = []
    for a in sorted(binds):
        b = binds[a]
        bound = keys.parse_combo(b["combo"]) is not None
        name = ACTION_NAMES.get(a) or (a[2:] if a.startswith("v_") else a).replace("_", " ")
        out.append({"id": a, "name": name, "category": action_category(a), "bound": bound,
                    "keys": (b["combo"].upper() + (" (hold)" if b["mode"] == "hold" else "")) if bound else "unbound",
                    "source": "keybind"})              # "game" once 5.0's TriggerGameAction is used
    out += [{"id": a, "name": name, "category": "Timers", "bound": True, "keys": "hub", "source": "hub"}
            for a, name in timers.Timers.ACTIONS.items()]      # not game actions: nothing to bind
    return out


ACTIONS_FILE = "game-actions.json"       # the game's own action list (5.0+), saved by probe_actions()
probe = {"done": False, "why": None}


async def probe_actions(stub, pb, metadata=None):
    """Ask the game for its triggerable actions (new in the 5.0 telemetry) and save the list.

    4.x doesn't have the call and answers UNIMPLEMENTED; that's logged once and not asked again this run.
    Any other failure (5.0 without the right passphrase, a timeout) is tried again on the next connect,
    so the list still arrives once the passphrase is fixed."""
    if probe["done"] or not hasattr(pb, "ListTriggerableActionsRequest"):
        return
    try:
        reply = await stub.ListTriggerableActions(pb.ListTriggerableActionsRequest(), timeout=5,
                                                  metadata=metadata)
    except Exception as e:
        code = getattr(e, "code", lambda: None)()
        why = code.name if code is not None else type(e).__name__
        if why == "UNIMPLEMENTED":
            probe["done"] = True
            log("game action list: not offered by this game version (UNIMPLEMENTED)")
        elif why != probe["why"] and why != "UNAUTHENTICATED":     # passphrase trouble: the stream says it
            log(f"game action list: not fetched ({why}), will try again on the next connect")
        probe["why"] = why
        return
    actions = [{"action_name": a.action_name, "category": a.category, "holdable": a.holdable}
               for a in reply.actions]
    if not actions:                              # 5.0 with Game Telemetry (Actions) off in SC: ask again next connect
        if probe["why"] != "EMPTY":
            log("game action list: empty - is Game Telemetry (and Game Telemetry Actions) on in SC's Options > FOIP?")
        probe["why"] = "EMPTY"
        return
    probe["done"] = True                         # once per bridge run is plenty
    try:
        import winsys
        path = os.path.join(winsys.data_dir(), ACTIONS_FILE)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"saved": time.strftime("%Y-%m-%d %H:%M:%S"), "bridge": VERSION, "actions": actions},
                      f, indent=1)
        log(f"game action list: {len(actions)} actions saved to {path}")
    except Exception as e:
        log(f"game action list: {len(actions)} actions, couldn't save them ({e})")


def auth_metadata():
    """gRPC metadata for Star Citizen 5.0's telemetry passphrase (none = 4.x style, no header)."""
    pp = config.get("passphrase") or ""
    return (("authorization", f"Bearer {pp}"),) if pp else None


AUTH_HELP = "copy it in Star Citizen: Options > FOIP > Game Telemetry Passphrase (click it), then paste it into the app's Settings"
QUIET_S = 10        # 5.0 sends frames in menus too, so this long connected without one means the game sends nothing
QUIET_HELP = ("connected, but the game sends no data - is telemetry turned on in the game? "
              "Star Citizen: Options > FOIP > Game Telemetry on (and Game Telemetry Actions for key presses)")


async def game_loop(address, args):
    import grpc
    from google.protobuf.json_format import MessageToDict

    said_waiting = False
    while True:
        pause = 3
        try:
            async with grpc.aio.insecure_channel(address) as channel:
                try:
                    await asyncio.wait_for(channel.channel_ready(), timeout=3)
                except asyncio.TimeoutError:
                    hub["quiet"] = False
                    await broadcast({"status": "no-game", "note": f"nothing on {address}"})
                    game_schema.update(said=None, exe=None)     # next game may be another channel or build
                    if not said_waiting:
                        log(f"waiting for the game on {address} (start SC with telemetry on)")
                        said_waiting = True
                    continue
                said_waiting = False
                pb = await asyncio.to_thread(get_schema, args)   # first connect to a game build: reads its exe once
                if pb is None:
                    await broadcast({"status": "no-game", "note": "schema"})
                    await asyncio.sleep(10)
                    continue
                md = auth_metadata()
                stub = pb.stub(channel)
                await probe_actions(stub, pb, md)
                call = stub.TelemetryStream(pb.TelemetryStreamRequest(), metadata=md)
                if not hub["auth"] and not hub["quiet"]:     # refused / silent: don't say this every retry
                    await broadcast({"status": "connected", "note": "waiting for frames (spawn in first)"})
                    log(f"connected to the game at {address}")
                cut = {"done": False}

                async def watch():          # 5.0 only: an empty stream means telemetry is off in SC
                    await asyncio.sleep(QUIET_S)
                    if hub["auth"]:
                        return
                    if not hub["quiet"]:
                        log(QUIET_HELP)
                    hub["quiet"] = True
                    await broadcast({"status": "connected", "note": "quiet"})
                    cut["done"] = True
                    call.cancel()           # reconnect, in case the stream only starts on a new call
                quiet = asyncio.create_task(watch()) if hasattr(pb, "ListTriggerableActionsRequest") else None
                try:
                    async for frame in call:
                        if quiet:
                            quiet.cancel()
                            quiet = None
                        if hub["auth"]:
                            hub["auth"] = None
                            log("passphrase accepted - telemetry is flowing")
                        if hub["quiet"]:
                            hub["quiet"] = False
                            log("telemetry is flowing")
                            asyncio.create_task(probe_actions(stub, pb, md))     # the list was empty until now
                        _count()
                        d = MessageToDict(frame, preserving_proto_field_name=True)
                        record(d)
                        await broadcast({"status": "live", "t": time.time(), "frame": d})
                except asyncio.CancelledError:
                    me = asyncio.current_task()
                    if not cut["done"] or (hasattr(me, "cancelling") and me.cancelling()):
                        raise                       # STOP, not our own cut
                    continue                # quiet: try a fresh call after the pause
                finally:
                    if quiet:
                        quiet.cancel()
                if cut["done"]:
                    continue
                log("the game ended the stream")
        except Exception as e:
            code = getattr(e, "code", lambda: None)()
            why = code.name if code is not None else type(e).__name__
            if why == "CANCELLED" and hub["quiet"]:      # our own cut after QUIET_S: not an error
                await asyncio.sleep(pause)
                continue
            hub["quiet"] = False
            if why == "UNAUTHENTICATED":         # 5.0: no or wrong 'authorization: Bearer <passphrase>'
                state = "wrong" if config.get("passphrase") else "missing"
                if hub["auth"] != state:
                    log("the game wants its telemetry passphrase - " + AUTH_HELP if state == "missing" else
                        "the game refused the passphrase (changed or regenerated in SC?) - " + AUTH_HELP)
                hub["auth"] = state
                await broadcast({"status": "no-game", "note": "passphrase"})
                pause = 5
            else:
                await broadcast({"status": "no-game", "note": why})
                if why != "UNAVAILABLE":
                    log(f"stream error: {why}: {e}")
        await asyncio.sleep(pause)      # game not running / not spawned yet / passphrase refused: try again


async def fake_loop():
    """Synthetic frames shaped like the real stream, enough to drive the pages."""
    log("FAKE mode: synthetic frames, no game")
    t0 = time.time()
    while True:
        t = (time.time() - t0) % 60
        # every 2 minutes: one landing as pilot, then 30 s on foot, then 30 s in a turret (automatic pages)
        lt = (time.time() - t0) % 120
        phase = "pilot" if lt < 60 else ("foot" if lt < 90 else "gunner")
        ralt = max(0.0, 300 * (1 - t / 35) ** 1.6) if t < 35 else (0.0 if t < 45 else (t - 45) * 20)
        gear = "VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED" if ralt < 120 else "VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED"
        dep = "VEHICLE_COMPONENT_DEPLOYMENT_STATE_"
        gear = dep + ("DEPLOYED" if ralt < 100 else "RETRACTED" if ralt > 140 else ("DEPLOYING" if t < 35 else "RETRACTING"))
        ann = lambda s: "ANNUNCIATOR_STATE_" + s
        frame = {   # same shape as a real 4.10 frame (see a capture from the 315p)
            "vehicle": {"state": {
                "name": "FAKE_315p_000000000000", "class_name": "FAKE_315p", "type": "VEHICLE_TYPE_SPACESHIP",
                "lights_enabled": True,
                "annunciators": {"pwr": ann("NOMINAL"), "wpn": ann("NOMINAL"), "thr": ann("NOMINAL"), "shld": ann("NOMINAL"),
                                 "cool": ann("MINOR_ON" if int(t) % 20 < 5 else "NOMINAL"), "qdrv": ann("OFF"), "radr": ann("NOMINAL"),
                                 "prox": ann("MINOR_ON" if 0 < ralt < 25 else "NOMINAL"), "hit": ann("NOMINAL"), "misl": ann("NOMINAL")},
                "flight": {
                    "state": {"is_landed": ralt == 0, "gear": gear},
                    "settings": {"ifcs_coupled": {"enabled": True, "active": True}, "ifcs_esp": {"enabled": True},
                                 "ifcs_gravity_compensation": {"enabled": True, "active": True},
                                 "ifcs_proximity_assist": {"enabled": True}, "ifcs_stability": {"enabled": True, "active": True},
                                 "ifcs_wind_compensation": {"enabled": True, "active": True},
                                 "ifcs_core": {"enabled": True, "active": True}},
                    "instruments": {"speed": 4 + ralt / 8, "radar_altitude": ralt if ralt > 0 else 2.37,
                                    "altitude": 3.4028235e38,
                                    "vertical_speed_indicator": -8.0 if t < 35 else (0.0 if t < 45 else 18.0),
                                    "heading": 0.0035},
                },
                "power": {"powerplants": True, "engines": True, "weapons": True, "coolers": True, "life_support": True,
                          "sensors": True, "shield_generators": True, "shield_emitters": True},
            }},
            "weapons": {"settings": {"gimbals_locked": True},
                        "weapons": [{"name": "FAKE_Repeater_S3_000000000001", "is_powered": True, "ready_to_fire": True,
                                     "contained_in_preset": True}] * 2,
                        "countermeasures": ([{"type": "COUNTERMEASURE_TYPE_DECOY"}, {"type": "COUNTERMEASURE_TYPE_NOISE"}]
                                            if phase == "gunner" else      # turret seats send no amounts
                                            [{"type": "COUNTERMEASURE_TYPE_DECOY", "amount": 48},
                                             {"type": "COUNTERMEASURE_TYPE_NOISE", "amount": 5}])},
            "actor": {"state": {"locomotion": "ACTOR_LOCOMOTION_STATE_" + ("SEATED" if phase != "foot" else "ON_FOOT"),
                                "crew_role": "ACTOR_CREW_ROLE_" + ("GUNNER" if phase == "gunner" else "PILOT")},
                      "vitals": {"heart_rate": 60 + 2 * math.sin(t), "body_temperature": {"current": 36.5, "max": 40.0},
                                 # on foot = outside on a Daymar-like moon (values from a real recording)
                                 "pressure": 0.01 if phase == "foot" else 1.0, "gravity": 0.36 if phase == "foot" else 1.0},
                      "environment": ({"external_temperature": -1.0} if phase == "foot"
                                      else {"external_temperature": 21.0, "breathable_atmosphere": True})},
        }
        if phase == "gunner":                               # light amp on for half of the turret phase
            frame["turret"] = {"light_amplification": True} if lt >= 105 else {}
        _count()
        frame["actor"]["state"]["uec_balance"] = "123"      # so the recorder's scrubbing gets exercised
        record(frame)
        await broadcast({"status": "live", "fake": True, "t": time.time(), "frame": frame})
        await asyncio.sleep(0.05)


async def replay_loop(path, speed, start, loop=0.0, freeze=False):
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if not rows:
        log(f"{path} is empty"); return
    t0 = rows[0]["t"]
    if freeze:                                      # photo mode: hold one frame
        r = next((r for r in rows if r["t"] - t0 >= start), rows[-1])
        rt = round(r["t"] - t0, 1)
        log(f"FREEZE {path} at {int(rt // 60)}:{rt % 60:04.1f}")
        while True:
            _count()
            await broadcast({"status": "live", "replay": rt, "t": time.time(), "frame": r["frame"]})
            await asyncio.sleep(0.1)
    end = start + loop if loop > 0 else float("inf")
    log(f"REPLAY {path}: {len(rows)} frames, {rows[-1]['t'] - t0:.0f} s, speed x{speed}, from {start:.0f} s"
        + (f", looping {loop:g} s" if loop > 0 else ""))
    first_start = start
    while True:
        prev = None
        for r in rows:
            rt = r["t"] - t0
            if rt < start:
                continue
            if rt > end:
                break
            if prev is not None:
                await asyncio.sleep(max(0.0, (rt - prev) / speed))
            prev = rt
            _count()
            await broadcast({"status": "live", "replay": round(rt, 1), "t": time.time(), "frame": r["frame"]})
        if loop > 0:
            start = first_start                     # photo loop: same few seconds again
            continue
        log("replay finished - starting again")
        start = 0


async def report():
    while True:
        await asyncio.sleep(10)
        dt = time.time() - stats["since"]
        if stats["frames"]:
            log(f"{stats['frames'] / dt:.1f} frames/s, {len(clients)} page(s), {deck.count()} stream deck(s)")
        stats.update(frames=0, since=time.time())


async def status_loop():
    """Keep hub{} current for the app (once a second; the log line above stays every 10 s)."""
    last, since = stats["total"], time.time()
    while True:
        await asyncio.sleep(1)
        now = time.time()
        hub.update(fps=(stats["total"] - last) / max(0.001, now - since), pages=len(clients), decks=deck.count())
        last, since = stats["total"], now


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=f"SC telemetry bridge {VERSION}")
    ap.add_argument("--game", default="127.0.0.1:2942")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--schema", default=None)       # a descriptor set file; default: read from StarCitizen.exe
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--channel", default="LIVE")
    ap.add_argument("--actionmaps", default=None)
    ap.add_argument("--sc-dir", default=None)
    ap.add_argument("--record", default=None)
    ap.add_argument("--replay", default=None)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--loop", type=float, default=0.0)
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--no-voice", action="store_true")              # pages play callouts themselves
    ap.add_argument("--no-deck", action="store_true")              # Stream Deck module off
    ap.add_argument("--passphrase", default=None)                   # SC 5.0 telemetry passphrase (secret: never logged)
    ap.add_argument("--allow-origin", action="append", default=[])   # extra Origin values to accept; "*" = any
    ap.add_argument("--direct-buttons", action="store_true")         # read MFD units here (> 32 buttons, WinWing)
    return ap.parse_args(argv)


def _reset():
    """Fresh state, so the app can STOP and START again in the same process."""
    global press_lock, latest
    press_lock = asyncio.Lock()
    latest = {"status": "starting"}
    clients.clear(); panels.clear(); last_press.clear(); origins.clear(); refused_logged.clear()
    stats.update(frames=0, since=time.time(), total=0)
    clock.flight = timers.FlightTimer()            # demo and game flights don't mix
    probe.update(done=False, why=None)
    hub.update(running=False, mode=None, game=None, fps=0.0, pages=0, decks=0, recording=None, error=None, auth=None)
    deck.state.update(latest={"status": "starting"}, failure=None, situation=None, candidate=(None, 0.0))


async def run(args):
    """The whole bridge. Returns when cancelled (the app's STOP) or if it can't start."""
    here = os.path.dirname(os.path.abspath(__file__))
    _reset()
    log(f"SC telemetry bridge {VERSION}")
    try:
        await _run(args, here)
    finally:
        stop_recording()
        hub.update(running=False, game=None, fps=0.0, pages=0, decks=0, auth=None)


async def _run(args, here):

    deck.log = log
    deck.BRIDGE_VERSION = VERSION
    deck.press_cb = handle_press
    deck.cx.timers = lambda: clock.state(time.monotonic())
    deck.catalog_actions = lambda: action_catalog(config["binds"])
    deck.catalog_keynames = lambda: keys.KEY_NAMES
    config["dry"] = args.dry_run or bool(args.replay) or args.fake    # replays and fakes never press keys
    config["deck"] = not getattr(args, "no_deck", False)
    config["deck_refused"] = False
    if not config["deck"]:
        log("Stream Deck module off: the hub won't serve a Stream Deck plugin")
    config["passphrase"] = (getattr(args, "passphrase", None) or os.environ.get("SC_TELEMETRY_PASSPHRASE", "")).strip()
    allowed_origins.clear()
    allowed_origins.update(ALLOWED_ORIGINS, getattr(args, "allow_origin", None) or [])
    allowed_origins.update({f"http://127.0.0.1:{args.port}", f"http://localhost:{args.port}"})   # pages we serve ourselves
    extra = allowed_origins - ALLOWED_ORIGINS - {f"http://127.0.0.1:{args.port}", f"http://localhost:{args.port}"}
    if extra:
        log(f"also accepting connections from: {', '.join(sorted(map(str, extra)))}")
    config["binds"] = keys.load_binds(args.actionmaps or keys.default_actionmaps(args.channel, args.sc_dir), log)
    keys.bind_report(config["binds"], log)
    init_voice(getattr(args, "no_voice", False))
    if args.dry_run:
        log("TEST MODE: presses are logged, no keys are sent")

    if args.record:                                  # only once the bridge can actually run
        start_recording(args.record)

    try:
        server = (serve(page_handler, "127.0.0.1", args.port, process_request=serve_page) if SERVES_PAGES
                  else serve(page_handler, "127.0.0.1", args.port))
        await server.__aenter__()
    except OSError:
        hub["error"] = f"port {args.port} is in use"
        log(f"can't open port {args.port}: another bridge (or the app) is already running - stop that one first")
        return
    try:
        log(f"pages connect to ws://127.0.0.1:{args.port}")
        if SERVES_PAGES and os.path.isfile(os.path.join(MFD_DIR, "mfd-live.html")):
            log(f"MFD panel served at http://127.0.0.1:{args.port}/mfd/")
        hub.update(running=True, mode="replay" if args.replay else "demo" if args.fake else "game")
        if getattr(args, "direct_buttons", False):
            direct.update(loop=asyncio.get_running_loop(), queued=False)
            pads = hidpads.DirectPads(log, pads_changed)
            if pads.start():
                direct["pads"] = pads
        source = (replay_loop(args.replay, args.speed, args.start, args.loop, args.freeze) if args.replay
                  else fake_loop() if args.fake else game_loop(args.game, args))
        await asyncio.gather(source, report(), status_loop(), timer_loop(),
                             *([deck.ticker()] if config["deck"] else []))
    finally:
        if direct["pads"] is not None:
            pads, direct["pads"], direct["loop"] = direct["pads"], None, None
            await asyncio.get_running_loop().run_in_executor(None, pads.stop)
        await server.__aexit__(None, None, None)


async def main():
    await run(parse_args())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
