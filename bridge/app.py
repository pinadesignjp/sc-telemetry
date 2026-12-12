"""SC Telemetry Hub - the desktop app.

One window instead of the .bat files: START / STOP / RECORD / DEMO, status lights, the modules (Stream
Deck, cockpit panel), the last few log lines and Settings. The bridge runs inside the app (see hub.py); the
full log goes to app.log in the data folder (%APPDATA%\\SC Telemetry).

    py app.py                 open the app
    py app.py --minimized     open minimised (what "Start with Windows" uses)
    py app.py --selftest FILE no window: start the bridge in demo mode, check frames arrive, write
                              the result to FILE and exit (0 = fine). Used by the release build.
"""
import asyncio
import glob
import json
import os
import queue
import sys
import threading
import time
import webbrowser
import tkinter as tk
import urllib.request
from tkinter import filedialog, font as tkfont

import audio
import bridge
import callouts
import cockpit
import ffb
import sounds
import hub as hubmod
import keys
import winsys

APP_NAME = "SC Telemetry Hub"
# Kept under the old name on purpose: the data folder (winsys.data_dir: settings, mute, radar offsets, recordings,
# logs) and the "Start with Windows" entry (winsys.RUN_NAME). Renaming those would lose settings / leave a
# stale autostart entry behind.
ICON_FILE = "icon.png"                        # optional window icon next to this file (square PNG, e.g. 256x256)
PLUGIN_ID = "com.pinadesign.sctelemetry"
LINKS = (("pinadesign.jp", "https://pinadesign.jp"),
         ("github.com/pinadesignjp/sc-telemetry", "https://github.com/pinadesignjp/sc-telemetry"))
HERE = os.path.dirname(os.path.abspath(__file__))
# where the plugin and the guides sit: next to the exe, or the repo while developing
APP_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(HERE)

# same colours as the Stream Deck keys (faces.py), on a slightly lifted black
BG, PANEL, LINE = "#07090a", "#111614", "#1f2824"
TEXT, LABEL, DIM, OFF = "#e6efe8", "#9fb8a4", "#6a7c6f", "#3a463c"
GREEN, AMBER, RED = "#3cff6e", "#ffb000", "#ff4040"

DEFAULT_SETTINGS = {"sc_dir": keys.SC_DIR_DEFAULT, "channel": "LIVE", "autostart_bridge": False,
                    # cockpit panel: display (Windows device name + size as a fallback), open with START / DEMO,
                    # read the Cougar MFD buttons
                    "panel_display": "", "panel_size": None, "panel_autostart": False, "panel_cougars": True,
                    # force feedback script (empty folder = the starcitizen-moza-ffb folder next to this one)
                    # ffb_stop_mode: "leave" = a running script finishes its session by itself (gear_ffb.py);
                    # "end" = STOP / quit / game gone ends it (scripts that never exit on their own, e.g. SC-FFB)
                    "ffb_dir": "", "ffb_script": "gear_ffb.py", "ffb_args": "", "ffb_python": "py",
                    "ffb_autostart": False, "ffb_stop_mode": "leave"}
PORT = 8765                                   # the bridge's default port (the app doesn't change it)
LOG_LINES = 8


# ------------------------------------------------------------------ settings and log file
class Store:
    def __init__(self):
        self.dir = winsys.data_dir()
        self.path = os.path.join(self.dir, "settings.json")
        self.recordings = os.path.join(self.dir, "recordings")
        self.settings = dict(DEFAULT_SETTINGS)
        try:
            with open(self.path, encoding="utf-8") as f:
                self.settings.update({k: v for k, v in json.load(f).items() if k in DEFAULT_SETTINGS})
        except (OSError, ValueError):
            pass

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, indent=2)


class LogFile:
    """app.log in the data folder; started fresh when it passes 1 MB."""

    def __init__(self, folder):
        self.path = os.path.join(folder, "app.log")
        self.lock = threading.Lock()
        try:
            if os.path.getsize(self.path) > 1_000_000:
                os.replace(self.path, self.path + ".old")
        except OSError:
            pass

    def write(self, line):
        with self.lock:
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass


def find_plugin():
    """The Stream Deck plugin shipped with the app (None if not there). Its XL profile comes inside it."""
    plugin = (glob.glob(os.path.join(APP_DIR, "*.streamDeckPlugin"))
              or glob.glob(os.path.join(APP_DIR, "streamdeck", "dist", "*.streamDeckPlugin")))
    return plugin[0] if plugin else None


def pick_font(root):
    have = set(tkfont.families(root))
    for name in ("Bahnschrift SemiCondensed", "Bahnschrift", "Segoe UI", "DejaVu Sans Condensed", "DejaVu Sans"):
        if name in have:
            return name
    return "TkDefaultFont"


# ------------------------------------------------------------------ widgets
class Light(tk.Canvas):
    def __init__(self, parent, size=12):
        super().__init__(parent, width=size, height=size, bg=parent["bg"], highlightthickness=0)
        self.dot = self.create_oval(1, 1, size - 1, size - 1, fill=OFF, outline="")

    def set(self, colour):
        self.itemconfigure(self.dot, fill=colour)


def flat_button(parent, text, command, f, width=None, fg=TEXT, bg=PANEL):
    b = tk.Button(parent, text=text, command=command, font=f, fg=fg, bg=bg, activebackground=LINE,
                  activeforeground=TEXT, disabledforeground=OFF, relief="flat", bd=0, highlightthickness=1,
                  highlightbackground=LINE, highlightcolor=LINE, padx=10, pady=6, cursor="hand2")
    if width:
        b.configure(width=width)
    return b


# ------------------------------------------------------------------ the window
class App:
    def __init__(self, root, minimized=False):
        self.root = root
        self.store = Store()
        self.logfile = LogFile(self.store.dir)
        self.lines = queue.Queue()
        self.hub = hubmod.Hub()
        self.busy = False                     # a stop/start is happening on a helper thread
        self.panel = cockpit.Panel(log=self._log_line)
        self.panel_note = ""                  # why the panel couldn't open, shown in its row
        self.panel_waiting = False            # waiting for the bridge to serve the page
        self.ffb = ffb.FfbRunner(self._game_up, log=self._log_line, log_path=os.path.join(self.store.dir, "ffb.log"))
        bridge.log_sinks.append(self._on_log)

        fam = pick_font(root)
        self.f_title = tkfont.Font(family=fam, size=15, weight="bold")
        self.f_big = tkfont.Font(family=fam, size=12, weight="bold")
        self.f = tkfont.Font(family=fam, size=10)
        self.f_small = tkfont.Font(family=fam, size=9)
        self.f_mono = tkfont.Font(family="Consolas" if "Consolas" in tkfont.families(root) else "TkFixedFont", size=9)

        root.title(APP_NAME)
        root.configure(bg=BG)
        self.icon = None
        icon = os.path.join(HERE, ICON_FILE)
        if os.path.isfile(icon):
            try:
                self.icon = tk.PhotoImage(file=icon)
                root.iconphoto(True, self.icon)        # title bar, taskbar and every window of the app
            except tk.TclError as e:
                self._on_log(f"{time.strftime('%H:%M:%S')} icon {icon} not usable: {e}")
        root.minsize(560, 0)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._build()
        self._log_line(f"{APP_NAME} {bridge.VERSION} - data folder {self.store.dir}")
        if minimized:
            root.iconify()
        if self.store.settings.get("autostart_bridge"):
            root.after(300, self.start_game)
        root.after(200, self._tick)

    # ---------------------------------------------------------------- layout
    def _section(self, title):
        frame = tk.Frame(self.root, bg=BG)
        frame.pack(fill="x", padx=14, pady=(10, 0))
        if title:
            tk.Label(frame, text=title, font=self.f_small, fg=LABEL, bg=BG).pack(anchor="w")
        return frame

    def _build(self):
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=14, pady=(12, 0))
        tk.Label(head, text="SC TELEMETRY HUB", font=self.f_title, fg=TEXT, bg=BG).pack(side="left")
        tk.Label(head, text="by pinadesign", font=self.f_small, fg=DIM, bg=BG).pack(side="left", padx=(8, 0), pady=(7, 0))
        tk.Label(head, text=f"v{bridge.VERSION}", font=self.f_small, fg=DIM, bg=BG).pack(side="right", pady=(6, 0))

        # status row: Hub / Game / frames
        row = tk.Frame(self._section(None), bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        row.pack(fill="x")
        self.status = {}
        for name in ("BRIDGE", "GAME", "FRAMES"):
            cell = tk.Frame(row, bg=PANEL)
            cell.pack(side="left", expand=True, fill="x", padx=10, pady=8)
            top = tk.Frame(cell, bg=PANEL)
            top.pack(anchor="w")
            light = Light(top)
            light.pack(side="left", padx=(0, 6))
            tk.Label(top, text=name, font=self.f_small, fg=LABEL, bg=PANEL).pack(side="left")
            value = tk.Label(cell, text="-", font=self.f_big, fg=TEXT, bg=PANEL, anchor="w")
            value.pack(anchor="w")
            self.status[name] = (light, value)

        # START / STOP / RECORD / DEMO
        bar = tk.Frame(self._section(None), bg=BG)
        bar.pack(fill="x")
        self.b_start = flat_button(bar, "START", self.start_game, self.f_big, fg=GREEN)
        self.b_stop = flat_button(bar, "STOP", self.stop, self.f_big)
        self.b_record = flat_button(bar, "RECORD", self.record, self.f_big, fg=RED)
        self.b_demo = flat_button(bar, "DEMO", self.start_demo, self.f_big, fg=AMBER)
        for i, b in enumerate((self.b_start, self.b_stop, self.b_record, self.b_demo)):
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            bar.grid_columnconfigure(i, weight=1, uniform="b")
        self.hint = tk.Label(self._section(None), text="", font=self.f_small, fg=DIM, bg=BG, anchor="w",
                             justify="left", wraplength=490)
        self.hint.pack(fill="x")

        # voice: landing callouts + warnings, spoken by the hub
        vsec = self._section("VOICE")
        vrow = tk.Frame(vsec, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        vrow.pack(fill="x", pady=(4, 0))
        self.voice_light = Light(vrow)
        self.voice_light.pack(side="left", padx=(10, 8), pady=10)
        text = tk.Frame(vrow, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(text, text="Callouts", font=self.f_big, fg=TEXT, bg=PANEL).pack(anchor="w")
        self.voice_state = tk.Label(text, text="", font=self.f_small, fg=DIM, bg=PANEL, anchor="w", justify="left",
                                    wraplength=300)
        self.voice_state.pack(anchor="w")
        self.b_mute = flat_button(vrow, "Mute", self.toggle_mute, self.f_small, width=6)
        self.b_mute.pack(side="right", padx=(4, 10))
        flat_button(vrow, "Sounds", lambda: SoundsDialog(self), self.f_small).pack(side="right", padx=(4, 0))

        # modules
        mods = self._section("MODULES")
        deck_row = tk.Frame(mods, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        deck_row.pack(fill="x", pady=(4, 0))
        self.deck_light = Light(deck_row)
        self.deck_light.pack(side="left", padx=(10, 8), pady=10)
        text = tk.Frame(deck_row, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(text, text="Stream Deck", font=self.f_big, fg=TEXT, bg=PANEL).pack(anchor="w")
        self.deck_state = tk.Label(text, text="", font=self.f_small, fg=DIM, bg=PANEL, anchor="w", justify="left",
                                   wraplength=300)
        self.deck_state.pack(anchor="w")
        self.plugin_file = find_plugin()
        self.b_plugin = flat_button(deck_row, "Install plugin", self.install_plugin, self.f_small)
        self.b_plugin.pack(side="right", padx=(4, 10))
        if not self.plugin_file:
            self.b_plugin.configure(state="disabled")

        panel_row = tk.Frame(mods, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        panel_row.pack(fill="x", pady=(6, 0))
        self.panel_light = Light(panel_row)
        self.panel_light.pack(side="left", padx=(10, 8), pady=10)
        text = tk.Frame(panel_row, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(text, text="Cockpit panel", font=self.f_big, fg=TEXT, bg=PANEL).pack(anchor="w")
        self.panel_state = tk.Label(text, text="", font=self.f_small, fg=DIM, bg=PANEL, anchor="w", justify="left",
                                    wraplength=300)
        self.panel_state.pack(anchor="w")
        self.b_panel = flat_button(panel_row, "Open", self.toggle_panel, self.f_small, width=6)
        self.b_panel.pack(side="right", padx=(4, 10))
        flat_button(panel_row, "Setup", lambda: PanelSetup(self), self.f_small).pack(side="right", padx=(4, 0))

        ffb_row = tk.Frame(mods, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        ffb_row.pack(fill="x", pady=(6, 0))
        self.ffb_light = Light(ffb_row)
        self.ffb_light.pack(side="left", padx=(10, 8), pady=10)
        text = tk.Frame(ffb_row, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(text, text="Force feedback", font=self.f_big, fg=TEXT, bg=PANEL).pack(anchor="w")
        self.ffb_state = tk.Label(text, text="", font=self.f_small, fg=DIM, bg=PANEL, anchor="w", justify="left",
                                  wraplength=300)
        self.ffb_state.pack(anchor="w")
        self.b_ffb = flat_button(ffb_row, "Start", self.toggle_ffb, self.f_small, width=6)
        self.b_ffb.pack(side="right", padx=(4, 10))
        flat_button(ffb_row, "Setup", lambda: FfbSetup(self), self.f_small).pack(side="right", padx=(4, 0))

        # last log lines
        logf = self._section("LOG")
        self.log = tk.Text(logf, height=LOG_LINES, font=self.f_mono, fg=LABEL, bg=PANEL, relief="flat",
                           highlightthickness=1, highlightbackground=LINE, wrap="none", padx=8, pady=6)
        self.log.pack(fill="x", pady=(4, 0))
        self.log.configure(state="disabled")

        # bottom
        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", padx=14, pady=12)
        flat_button(foot, "Settings", self.open_settings, self.f).pack(side="left")
        flat_button(foot, "Recordings", self.open_recordings, self.f).pack(side="left", padx=6)
        flat_button(foot, "Full log", lambda: winsys.open_path(self.logfile.path), self.f).pack(side="left")
        flat_button(foot, "Info", lambda: Info(self), self.f).pack(side="right")

    # ---------------------------------------------------------------- log
    def _on_log(self, line):                      # any thread
        self.logfile.write(line)
        self.lines.put(line)

    def _log_line(self, msg):
        self._on_log(f"{time.strftime('%H:%M:%S')} {msg}")

    def _drain_log(self):
        new = []
        while True:
            try:
                new.append(self.lines.get_nowait())
            except queue.Empty:
                break
        # the startup list of every key bind is long and only useful in the full log
        new = [l for l in new if not l[9:].startswith("  ")]
        if not new:
            return
        self.log.configure(state="normal")
        self.log.insert("end", "\n".join(new) + "\n")
        extra = int(self.log.index("end-1c").split(".")[0]) - LOG_LINES - 1
        if extra > 0:
            self.log.delete("1.0", f"{extra + 1}.0")
        self.log.configure(state="disabled")
        self.log.see("end")

    # ---------------------------------------------------------------- actions
    def _argv(self, demo=False, record=None):
        if demo:
            return ["--fake"]
        s = self.store.settings
        argv = ["--sc-dir", s["sc_dir"], "--channel", s["channel"]]
        if record:
            argv += ["--record", record]
        return argv

    def _new_recording(self):
        return os.path.join(self.store.recordings, f"session-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")

    def _restart(self, argv):
        """Stop whatever runs (helper thread, the stop can take a second), then start with argv."""
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                self.hub.stop()
                if argv is not None:
                    self.hub.start(argv)
            finally:
                self.busy = False
        threading.Thread(target=work, daemon=True).start()

    def start_game(self):
        if self.hub.running and bridge.hub["mode"] == "game":
            return
        self._restart(self._argv())
        self._panel_with_start()
        if self.store.settings.get("ffb_autostart"):
            self.start_ffb()

    def start_demo(self):
        if self.hub.running and bridge.hub["mode"] == "demo":
            return
        self._restart(self._argv(demo=True))
        self._panel_with_start()

    def stop(self):
        threading.Thread(target=self.panel.close, daemon=True).start()   # finding the browser takes a moment
        self.ffb.stop()                                    # "leave": the script finishes by itself; "end": ended now
        self._restart(None)

    # ---------------------------------------------------------------- voice
    def toggle_mute(self):
        """Same switch as OSB 11 on the panel: runs on the bridge's thread, every page follows."""
        if self.hub.running and self.hub.loop is not None and not self.hub.loop.is_closed():
            asyncio.run_coroutine_threadsafe(bridge.set_muted(not bridge.voice["muted"]), self.hub.loop)

    def reload_sounds(self):
        """After the Sounds list changed a file: the running bridge picks it up at once."""
        self.hub.call(bridge.load_sounds)

    # ---------------------------------------------------------------- force feedback
    def _game_up(self):
        h = bridge.hub
        return self.hub.running and h["mode"] == "game" and h["game"] in ("connected", "live")

    def ffb_config(self):
        s = self.store.settings
        return {"dir": s.get("ffb_dir") or os.path.join(os.path.dirname(APP_DIR), "starcitizen-moza-ffb"),
                "script": s.get("ffb_script") or "gear_ffb.py", "args": s.get("ffb_args") or "",
                "python": s.get("ffb_python") or "py", "stop_mode": s.get("ffb_stop_mode") or "leave"}

    def start_ffb(self):
        err = self.ffb.start(self.ffb_config())
        if err:
            self._log_line(f"ffb: {err}")

    def toggle_ffb(self):
        if self.ffb.active:
            self.ffb.stop()
        else:
            self.start_ffb()

    # ---------------------------------------------------------------- cockpit panel
    def _panel_with_start(self):
        if self.store.settings.get("panel_autostart") and not self.panel.open:
            self.open_panel()

    def toggle_panel(self):
        if self.panel.open:
            self.panel.close()
        else:
            self.open_panel()

    def open_panel(self):
        """Open the panel once the bridge serves the page (it may still be starting)."""
        if self.panel_waiting or self.panel.open:
            return
        s = self.store.settings
        display, note = cockpit.find_display(cockpit.list_displays(), s.get("panel_display"), s.get("panel_size"))
        self.panel_note = note or ""
        if note:
            self._log_line(f"cockpit panel: {note}")
        if display is None:
            return
        url = cockpit.panel_url(PORT, s.get("panel_cougars", True))
        self.panel_waiting = True

        def work():
            try:
                for _ in range(40):                       # up to ~20 s: START may still be connecting
                    try:
                        with urllib.request.urlopen(url, timeout=1) as r:
                            if r.status == 200:
                                break
                    except OSError:
                        pass
                    time.sleep(0.5)
                else:
                    self.panel_note = "the bridge isn't serving the page - START or DEMO first"
                    return
                err = self.panel.show(url, display)
                self.panel_note = err or ""
                if err:
                    self._log_line(f"cockpit panel: {err}")
            finally:
                self.panel_waiting = False
        threading.Thread(target=work, daemon=True).start()

    def record(self):
        if self.hub.running and bridge.hub["mode"] == "game":
            if bridge.hub["recording"]:
                self.hub.call(bridge.stop_recording)
            else:
                self.hub.call(bridge.start_recording, self._new_recording())
        elif not self.hub.running:
            self._restart(self._argv(record=self._new_recording()))

    def install_plugin(self):
        self._log_line("opening the plugin file - the Stream Deck app asks to install it")
        winsys.open_path(self.plugin_file)

    def open_recordings(self):
        os.makedirs(self.store.recordings, exist_ok=True)
        winsys.open_path(self.store.recordings)

    def open_settings(self):
        Settings(self)

    def quit(self):
        self.root.withdraw()                       # looks closed at once; the bridge needs a moment
        self.ffb.stop()                            # "leave": left to finish its session; "end": ended now
        self.panel.close()
        self.hub.stop()
        self.root.destroy()

    # ---------------------------------------------------------------- status
    def _tick(self):
        self._drain_log()
        h, running = bridge.hub, self.hub.running
        light, value = self.status["BRIDGE"]
        if self.busy:
            light.set(AMBER); value.configure(text="...")
        elif running:
            light.set(GREEN if h["mode"] == "game" else AMBER)
            value.configure(text={"game": "RUNNING", "demo": "DEMO", "replay": "REPLAY"}.get(h["mode"], "STARTING"))
        else:
            light.set(RED if h["error"] else OFF); value.configure(text="ERROR" if h["error"] else "STOPPED")

        light, value = self.status["GAME"]
        if running and h["mode"] == "game":
            state = {"live": (GREEN, "LIVE"), "connected": (AMBER, "SPAWN IN"), "no-game": (AMBER, "WAITING")}
            c, t = state.get(h["game"], (AMBER, "WAITING"))
            light.set(c); value.configure(text=t)
        else:
            light.set(OFF); value.configure(text="DEMO DATA" if running and h["mode"] == "demo" else "-")

        light, value = self.status["FRAMES"]
        live = running and h["fps"] > 0.5
        light.set(GREEN if live else OFF)
        value.configure(text=f"{h['fps']:.0f} /s" if running else "-")

        recording = running and h["recording"]
        self.b_record.configure(text="REC ● STOP" if recording else "RECORD",
                                state="normal" if (not running or h["mode"] == "game") and not self.busy else "disabled")
        self.b_stop.configure(state="normal" if running and not self.busy else "disabled")
        self.b_start.configure(state="disabled" if self.busy or (running and h["mode"] == "game") else "normal")
        self.b_demo.configure(state="disabled" if self.busy or (running and h["mode"] == "demo") else "normal")
        self.hint.configure(text=self._hint(running, h), fg=RED if (h["error"] and not running) else DIM)

        installed = winsys.streamdeck_plugin_installed(PLUGIN_ID)
        if running and h["decks"]:
            self.deck_light.set(GREEN)
            self.deck_state.configure(text=f"{h['decks']} Stream Deck plugin connection(s)" if h["decks"] > 1
                                      else "Stream Deck connected")
        elif installed is False:
            self.deck_light.set(AMBER)
            self.deck_state.configure(text="plugin not installed - click Install plugin")
        elif running:
            self.deck_light.set(AMBER)
            self.deck_state.configure(text="waiting for the Stream Deck app (is it running, with an SC key on the deck?)")
        else:
            self.deck_light.set(OFF)
            self.deck_state.configure(text="press START or DEMO")

        v = bridge.voice
        player = v.get("player")
        if not running or player is None:
            self.voice_light.set(OFF)
            self.voice_state.configure(text="press START or DEMO - Sounds works any time")
        elif not v["enabled"]:
            self.voice_light.set(OFF)
            self.voice_state.configure(text="off - the panels play their own callouts")
        else:
            have = player.available()
            yours = sum(1 for x in have if player.source.get(x) == 0 and len(player.folders) > 1)
            count = f"{len(have)} sounds" + (f", {yours} yours" if yours else "")
            self.voice_light.set(AMBER if v["muted"] else GREEN)
            self.voice_state.configure(text=("muted" if v["muted"] else "on") + f" · {count}")
        self.b_mute.configure(text="Unmute" if v.get("muted") else "Mute",
                              state="normal" if running and player is not None and v["enabled"] else "disabled")

        s = self.store.settings
        if self.panel.open:
            self.panel_light.set(GREEN)
            self.panel_state.configure(text="open" + (f" - {self.panel_note}" if self.panel_note else ""))
        elif self.panel_waiting:
            self.panel_light.set(AMBER)
            self.panel_state.configure(text="opening (waiting for the bridge)...")
        else:
            self.panel_light.set(AMBER if self.panel_note else OFF)
            self.panel_state.configure(text=self.panel_note or (
                "no display chosen - click Setup" if not s.get("panel_display")
                else "closed" + (" - opens with START / DEMO" if s.get("panel_autostart") else "")))
        self.b_panel.configure(text="Close" if self.panel.open else "Open",
                               state="disabled" if self.panel_waiting else "normal")

        f = self.ffb
        colour = {"running": GREEN, "waiting": AMBER, "retry": AMBER, "error": RED}.get(f.state, OFF)
        if f.script_running and not f.active:
            colour = AMBER                                   # stopped, but the script still finishes its session
        self.ffb_light.set(colour)
        if f.state == "waiting" and not self.hub.running:
            state = "waiting for START (the game connection)"
        else:
            state = f.note or ("off" + (" - starts with START" if s.get("ffb_autostart") else ""))
        self.ffb_state.configure(text=state)
        self.b_ffb.configure(text="Stop" if f.active else "Start")
        self.root.after(250, self._tick)

    def _hint(self, running, h):
        if self.busy:
            return "stopping / starting..."
        if not running:
            if h["error"]:
                return f"Couldn't start: {h['error']}."
            return "START for the game, DEMO for made-up flight data (no game needed, no keys pressed)."
        if h["recording"]:
            return f"Recording to {os.path.basename(h['recording'])} - press REC ● STOP to finish it."
        if h["mode"] == "demo":
            return "Demo data: the deck moves without the game. Keys don't press anything in demo mode."
        if h["game"] == "no-game":
            telem = winsys.telemetry_enabled()
            if telem is False:
                return "Telemetry is OFF for your Windows user: Settings → Enable telemetry, then restart the RSI Launcher."
            return "Waiting for Star Citizen. Start the game; this can stay running."
        if h["game"] == "connected":
            return "Connected - data starts once you've spawned in."
        return "Live. Keep this window open (or minimised) while you play."


class SoundsDialog:
    """Every callout / warning sound: hear it, replace it with your own WAV, or go back to the default."""

    def __init__(self, app):
        self.app = app
        self.data_dir = app.store.dir
        self.folders = [sounds.user_dir(self.data_dir), os.path.join(bridge.MFD_DIR, "callouts")]
        w = self.w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Sounds")
        w.transient(app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small
        tk.Label(w, text="CALLOUT AND WARNING SOUNDS", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(w, text="Your WAV files are checked, trimmed (silence at start and end) and copied to your sounds folder.\n"
                         "16-bit PCM WAV, 0.1-10 s. Loudness is kept as it is - use Play to compare.",
                 font=fs, fg=DIM, bg=BG, justify="left").pack(anchor="w", padx=14)
        self.rows = tk.Frame(w, bg=BG)
        self.rows.pack(fill="x", padx=14, pady=(8, 0))
        self.note = tk.Label(w, text="", font=fs, fg=DIM, bg=BG, justify="left", wraplength=520)
        self.note.pack(anchor="w", padx=14, pady=(8, 0))
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        flat_button(row, "Close", w.destroy, f).pack(side="right")
        flat_button(row, "Open my sounds folder", lambda: winsys.open_path(self.folders[0]), fs).pack(side="left")
        self.build_rows()

    def build_rows(self):
        for child in self.rows.winfo_children():
            child.destroy()
        fs = self.app.f_small
        for i, slot in enumerate(callouts.SLOTS):
            path, src = sounds.resolve(slot, self.folders)
            secs = audio.wav_seconds(path) if path else None
            where = "missing" if path is None else "yours" if src == 0 else "default"
            colour = RED if path is None else GREEN if src == 0 else LABEL
            tk.Label(self.rows, text=sounds.label(slot), font=self.app.f, fg=TEXT, bg=BG, anchor="w", width=12
                     ).grid(row=i, column=0, sticky="w", pady=1)
            tk.Label(self.rows, text=where + (f"  {secs:.2f} s" if secs else ""), font=fs, fg=colour, bg=BG,
                     anchor="w", width=16).grid(row=i, column=1, sticky="w")
            b = flat_button(self.rows, "Play", lambda p=path: self.play(p), fs)
            b.grid(row=i, column=2, padx=(4, 0), pady=1)
            if path is None:
                b.configure(state="disabled")
            flat_button(self.rows, "Replace...", lambda sl=slot: self.replace(sl), fs).grid(row=i, column=3, padx=(4, 0))
            r = flat_button(self.rows, "Reset", lambda sl=slot: self.reset(sl), fs)
            r.grid(row=i, column=4, padx=(4, 0))
            if src != 0:
                r.configure(state="disabled")

    def play(self, path):
        if audio.IS_WINDOWS:
            try:
                audio.winsound.PlaySound(path, audio.winsound.SND_FILENAME | audio.winsound.SND_ASYNC
                                         | audio.winsound.SND_NODEFAULT)
            except RuntimeError as e:
                self.note.configure(text=f"couldn't play it: {e}", fg=RED)
        else:
            self.note.configure(text=f"(not on Windows - would play {os.path.basename(path)})", fg=DIM)

    def replace(self, slot):
        src = filedialog.askopenfilename(parent=self.w, title=f"Sound for {sounds.label(slot)}",
                                         filetypes=[("WAV files", "*.wav"), ("All files", "*.*")])
        if not src:
            return
        try:
            before, after = sounds.replace(slot, src, self.data_dir)
        except (ValueError, OSError) as e:
            self.note.configure(text=f"{sounds.label(slot)}: {e}", fg=RED)
            return
        trimmed = f" (trimmed from {before:.2f} s to {after:.2f} s)" if before - after > 0.01 else ""
        self.note.configure(text=f"{sounds.label(slot)}: now yours{trimmed}.", fg=GREEN)
        self.app._log_line(f"sound {slot}: replaced with {os.path.basename(src)}{trimmed}")
        self.app.reload_sounds()
        self.build_rows()

    def reset(self, slot):
        if sounds.reset(slot, self.data_dir):
            self.note.configure(text=f"{sounds.label(slot)}: back to the default.", fg=LABEL)
            self.app._log_line(f"sound {slot}: back to the default")
            self.app.reload_sounds()
        self.build_rows()


class FfbSetup:
    """Where the force feedback script is and how it starts."""

    def __init__(self, app):
        self.app = app
        s = app.store.settings
        cfg = app.ffb_config()
        w = self.w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Force feedback")
        w.transient(app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small

        def entry(label, value, browse=None):
            tk.Label(w, text=label, font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
            row = tk.Frame(w, bg=BG)
            row.pack(fill="x", padx=14)
            var = tk.StringVar(value=value)
            tk.Entry(row, textvariable=var, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT, relief="flat",
                     highlightthickness=1, highlightbackground=LINE, width=52).pack(side="left", ipady=4)
            if browse:
                flat_button(row, "Browse", lambda: browse(var), fs).pack(side="left", padx=(6, 0))
            return var

        self.dir = entry("FFB FOLDER (e.g. your starcitizen-moza-ffb copy)", cfg["dir"], self.browse)
        self.script = entry("SCRIPT", cfg["script"])
        self.args = entry("EXTRA ARGUMENTS (optional)", cfg["args"])
        self.python = entry("PYTHON COMMAND", cfg["python"])
        tk.Label(w, text="The script runs with the game: started when the game is connected, again for every session.\n"
                         "Not in DEMO. MOZA Cockpit must be running for the base to produce force.\n"
                         "gear_ffb.py ends by itself when the game closes, so it is never stopped mid-session.\n"
                         "SC-FFB's bridge.py keeps waiting for the next game instead: tick \"End the script\" for it.",
                 font=fs, fg=DIM, bg=BG, justify="left").pack(anchor="w", padx=14, pady=(10, 0))
        self.autostart = tk.BooleanVar(value=bool(s.get("ffb_autostart")))
        self.end_it = tk.BooleanVar(value=s.get("ffb_stop_mode") == "end")
        for i, (text, var) in enumerate((
                ("Start force feedback with START", self.autostart),
                ("End the script on STOP / quit and when the game closes (needed for SC-FFB)", self.end_it))):
            tk.Checkbutton(w, text=text, variable=var, font=f, fg=TEXT, bg=BG, selectcolor=PANEL, highlightthickness=0,
                           activebackground=BG, activeforeground=TEXT).pack(anchor="w", padx=10, pady=(8 if i == 0 else 0, 0))
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        self.note = tk.Label(row, text="", font=fs, fg=DIM, bg=BG)
        self.note.pack(side="left")
        flat_button(row, "Save", self.save, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)

    def browse(self, var):
        d = filedialog.askdirectory(parent=self.w, initialdir=var.get() or "C:\\")
        if d:
            var.set(os.path.normpath(d))

    def save(self):
        d, script = self.dir.get().strip(), self.script.get().strip() or "gear_ffb.py"
        if not os.path.isfile(os.path.join(d, script)):
            self.note.configure(text=f"{script} not found in that folder", fg=RED)
            return
        s = self.app.store.settings
        default_dir = os.path.join(os.path.dirname(APP_DIR), "starcitizen-moza-ffb")
        s.update(ffb_dir="" if os.path.normcase(d) == os.path.normcase(default_dir) else d, ffb_script=script,
                 ffb_args=self.args.get().strip(), ffb_python=self.python.get().strip() or "py",
                 ffb_autostart=bool(self.autostart.get()), ffb_stop_mode="end" if self.end_it.get() else "leave")
        try:
            self.app.store.save()
        except OSError as e:
            self.note.configure(text=f"couldn't save: {e}", fg=RED)
            return
        if not self.app.ffb.script_running:             # a running script keeps the mode it was started with
            self.app.ffb.stop_mode = s["ffb_stop_mode"]
        if self.app.ffb.state == "error":
            self.app.ffb.state, self.app.ffb.note = "off", ""
        self.w.destroy()


class PanelSetup:
    """Pick the panel's display (with an Identify flash on every screen) and how it opens."""

    def __init__(self, app):
        self.app = app
        s = app.store.settings
        w = self.w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Cockpit panel")
        w.transient(app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small
        self.displays = cockpit.list_displays()

        tk.Label(w, text="DISPLAY FOR THE PANEL", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        self.choice = tk.StringVar(value=s.get("panel_display") or "")
        if not self.displays:
            tk.Label(w, text="(the display list needs Windows)", font=f, fg=DIM, bg=BG).pack(anchor="w", padx=14)
        for d in self.displays:
            tk.Radiobutton(w, text=cockpit.describe(d), value=d["id"], variable=self.choice, font=f, fg=TEXT, bg=BG,
                           highlightthickness=0, selectcolor=PANEL, activebackground=BG, activeforeground=TEXT
                           ).pack(anchor="w", padx=10)
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=(6, 0))
        flat_button(row, "Identify", self.identify, fs).pack(side="left")
        tk.Label(row, text="shows each display's number on it for 3 s", font=fs, fg=DIM, bg=BG).pack(side="left", padx=8)

        tk.Label(w, text="OPENING", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        self.autostart = tk.BooleanVar(value=bool(s.get("panel_autostart")))
        self.cougars = tk.BooleanVar(value=bool(s.get("panel_cougars", True)))
        for text, var in (("Open the panel with START / DEMO (closes with STOP)", self.autostart),
                          ("This panel reads the Cougar MFD buttons", self.cougars)):
            tk.Checkbutton(w, text=text, variable=var, font=f, fg=TEXT, bg=BG, selectcolor=PANEL, highlightthickness=0,
                           activebackground=BG, activeforeground=TEXT).pack(anchor="w", padx=10)

        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        flat_button(row, "Save", self.save, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)

    def identify(self):
        for d in self.displays:
            t = tk.Toplevel(self.app.root, bg=PANEL)
            t.overrideredirect(True)
            t.attributes("-topmost", True)
            size = 220
            t.geometry(f"{size}x{size}+{d['x'] + (d['w'] - size) // 2}+{d['y'] + (d['h'] - size) // 2}")
            tk.Label(t, text=str(d["n"]), font=(self.app.f_title.actual("family"), 96, "bold"), fg=GREEN, bg=PANEL
                     ).pack(expand=True, fill="both")
            t.after(3000, t.destroy)

    def save(self):
        s = self.app.store.settings
        chosen = next((d for d in self.displays if d["id"] == self.choice.get()), None)
        moved = chosen is not None and chosen["id"] != s.get("panel_display")
        if chosen is not None:
            s.update(panel_display=chosen["id"], panel_size=[chosen["w"], chosen["h"]])
        cougars_changed = bool(self.cougars.get()) != bool(s.get("panel_cougars", True))
        s.update(panel_autostart=bool(self.autostart.get()), panel_cougars=bool(self.cougars.get()))
        try:
            self.app.store.save()
        except OSError as e:
            self.app._log_line(f"couldn't save settings: {e}")
        self.app.panel_note = ""
        if self.app.panel.open and (moved or cougars_changed):     # reopen where / how it now should be
            self.app.panel.close()
            self.app.open_panel()
        self.w.destroy()


class Settings:
    def __init__(self, app):
        self.app = app
        s = app.store.settings
        w = self.w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Settings")
        w.transient(app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small

        def label(text, parent=w):
            tk.Label(parent, text=text, font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))

        label("STAR CITIZEN FOLDER (the one with LIVE / PTU in it)")
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14)
        self.sc_dir = tk.StringVar(value=s["sc_dir"])
        tk.Entry(row, textvariable=self.sc_dir, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT, relief="flat",
                 highlightthickness=1, highlightbackground=LINE, width=52).pack(side="left", ipady=4)
        flat_button(row, "Browse", self.browse, fs).pack(side="left", padx=(6, 0))

        label("CHANNEL")
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14)
        self.channel = tk.StringVar(value=s["channel"])
        for ch in ("LIVE", "PTU"):
            tk.Radiobutton(row, text=ch, value=ch, variable=self.channel, font=f, fg=TEXT, bg=BG, highlightthickness=0,
                           selectcolor=PANEL, activebackground=BG, activeforeground=TEXT).pack(side="left", padx=(0, 12))

        label("STARTING")
        self.autostart = tk.BooleanVar(value=bool(s.get("autostart_bridge")))
        self.with_windows = tk.BooleanVar(value=winsys.start_with_windows())
        for text, var, ok in (("Start the bridge when the app opens", self.autostart, True),
                              ("Start the app with Windows (minimised)", self.with_windows, winsys.IS_WINDOWS)):
            tk.Checkbutton(w, text=text, variable=var, font=f, fg=TEXT, bg=BG, selectcolor=PANEL, highlightthickness=0,
                           activebackground=BG, activeforeground=TEXT, disabledforeground=OFF,
                           state="normal" if ok else "disabled").pack(anchor="w", padx=10)

        label("STAR CITIZEN TELEMETRY (a setting for your Windows user)")
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14)
        self.telem = tk.Label(row, text="", font=f, fg=TEXT, bg=BG, width=18, anchor="w")
        self.telem.pack(side="left")
        self.b_on = flat_button(row, "Enable telemetry", lambda: self.telemetry(True), fs)
        self.b_off = flat_button(row, "Disable", lambda: self.telemetry(False), fs)
        self.b_on.pack(side="left")
        self.b_off.pack(side="left", padx=6)
        self.telem_note = tk.Label(w, text="", font=fs, fg=DIM, bg=BG, justify="left", wraplength=470)
        self.telem_note.pack(anchor="w", padx=14, pady=(4, 0))
        self._show_telemetry()

        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        flat_button(row, "Save", self.save, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)
        self.note = tk.Label(row, text="", font=fs, fg=DIM, bg=BG)
        self.note.pack(side="left")

    def browse(self):
        d = filedialog.askdirectory(parent=self.w, initialdir=self.sc_dir.get() or "C:\\")
        if d:
            self.sc_dir.set(os.path.normpath(d))

    def _show_telemetry(self, note=None):
        on = winsys.telemetry_enabled()
        if on is None:
            self.telem.configure(text="(Windows only)", fg=DIM)
            for b in (self.b_on, self.b_off):
                b.configure(state="disabled")
        else:
            self.telem.configure(text="ON" if on else "OFF", fg=GREEN if on else AMBER)
            self.b_on.configure(state="disabled" if on else "normal")
            self.b_off.configure(state="normal" if on else "disabled")
        self.telem_note.configure(text=note or "Star Citizen 4.x only sends telemetry when this is on. "
                                               "Nothing else on your PC changes.")

    def telemetry(self, on):
        err = winsys.set_telemetry(on)
        if err:
            self._show_telemetry(f"Couldn't change it: {err}")
            return
        self.app._log_line(f"telemetry setting {'enabled' if on else 'removed'} for this Windows user")
        self._show_telemetry("Done. Now QUIT the RSI Launcher completely (also from the tray icon) and start it "
                             "again - a launcher that was already open won't see the change.")

    def save(self):
        s = self.app.store.settings
        changed = (s["sc_dir"], s["channel"]) != (self.sc_dir.get().strip(), self.channel.get())
        s.update(sc_dir=self.sc_dir.get().strip() or keys.SC_DIR_DEFAULT, channel=self.channel.get(),
                 autostart_bridge=bool(self.autostart.get()))
        try:
            self.app.store.save()
        except OSError as e:
            self.note.configure(text=f"couldn't save: {e}", fg=RED)
            return
        if winsys.IS_WINDOWS and self.with_windows.get() != winsys.start_with_windows():
            err = winsys.set_start_with_windows(self.with_windows.get())
            if err:
                self.note.configure(text=f"start with Windows: {err}", fg=RED)
                return
        if changed and self.app.hub.running and bridge.hub["mode"] == "game":
            self.app._log_line("settings saved - restarting the bridge to use them")
            self.app._restart(self.app._argv())
        self.w.destroy()


class Info:
    """Credits, links and where the app keeps its files."""

    def __init__(self, app):
        w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Info")
        w.transient(app.root)
        w.resizable(False, False)
        pad = {"padx": 18, "anchor": "w"}

        tk.Label(w, text="SC TELEMETRY HUB", font=app.f_title, fg=TEXT, bg=BG).pack(pady=(16, 0), **pad)
        tk.Label(w, text=f"version {bridge.VERSION}  ·  by pinadesign", font=app.f, fg=LABEL, bg=BG).pack(**pad)
        tk.Label(w, text="Live Star Citizen telemetry for your cockpit: voice callouts, MFD panel,\n"
                         "Stream Deck and force feedback.", font=app.f, fg=TEXT, bg=BG, justify="left"
                 ).pack(pady=(12, 0), **pad)

        links = tk.Frame(w, bg=BG)
        links.pack(pady=(12, 0), **pad)
        for text, url in LINKS:
            link = tk.Label(links, text=text, font=app.f, fg=GREEN, bg=BG, cursor="hand2")
            link.pack(anchor="w")
            link.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))

        notes = ("Telemetry schema from SpartanWolf723's unofficial research "
                 "(github.com/SpartanWolf723/sc-telemetry-api) - thank you.\n\n"
                 "Built with AI assistance. The code was written with the help of Claude (Anthropic); design, "
                 "decisions and testing on real hardware are the author's.\n\n"
                 "MIT licence - see LICENSE, NOTICE.md and THIRD_PARTY_NOTICES.md next to the app.\n\n"
                 "Not affiliated with Cloud Imperium Games or Elgato. Star Citizen is a trademark of "
                 "Cloud Imperium Games; Stream Deck is a trademark of Elgato.")
        tk.Label(w, text=notes, font=app.f_small, fg=DIM, bg=BG, justify="left", wraplength=420
                 ).pack(pady=(14, 0), **pad)
        tk.Label(w, text=f"Settings, log and recordings: {app.store.dir}", font=app.f_small, fg=DIM, bg=BG,
                 justify="left", wraplength=420).pack(pady=(10, 0), **pad)
        flat_button(w, "Close", w.destroy, app.f).pack(anchor="e", padx=18, pady=16)


# ------------------------------------------------------------------ self-test (release build)
def selftest(out_path):
    """Start the bridge in demo mode without a window, check frames flow, stop it, report."""
    lines = []
    bridge.log_sinks.append(lines.append)
    h, ok = hubmod.Hub(), False
    try:
        mods = bridge.load_proto(bridge.find_proto_dir(HERE))
        lines.append(f"schema loaded: {mods is not None}")
        h.start(["--fake", "--port", "8799"])
        for _ in range(50):
            time.sleep(0.2)
            if bridge.hub["fps"] > 5:
                break
        ok = mods is not None and bridge.hub["running"] and bridge.hub["fps"] > 5
        lines.append(f"fps {bridge.hub['fps']:.1f}")
    finally:
        h.stop()
        lines.append("SELFTEST " + ("OK" if ok else "FAILED"))
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0 if ok else 1


def main():
    argv = sys.argv[1:]
    if "--selftest" in argv:
        i = argv.index("--selftest")
        out = argv[i + 1] if i + 1 < len(argv) else "selftest.txt"
        sys.exit(selftest(out))
    if sys.platform == "win32":
        try:                                         # sharp text on high-DPI screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root, minimized="--minimized" in argv)
    root.mainloop()


if __name__ == "__main__":
    main()
