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
import re
import sys
import threading
import time
import webbrowser
import tkinter as tk
import urllib.request
from tkinter import filedialog, messagebox, font as tkfont

import audio
import bridge
import callouts
import cockpit
import ffb
import ffbsettings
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
                    # Star Citizen 5.0's telemetry passphrase (Options > FOIP); sent to the game, never logged
                    "game_passphrase": "",
                    # Stream Deck module: off = the hub turns our plugin away (for another Stream Deck plugin)
                    "deck_enabled": True,
                    # cockpit windows: open with START / DEMO. Which windows, displays and screens: the cockpit
                    # layout (bridge.py). panel_display / panel_size: the single panel's display before windows
                    # existed, moved into the layout once (App._migrate_panel_display)
                    "panel_display": "", "panel_size": None, "panel_autostart": False,
                    # MFD buttons read by the bridge, not the browser (units with more than 32 buttons: WinWing)
                    "mfd_direct_buttons": False,
                    # force feedback script (empty folder = the starcitizen-moza-ffb folder next to this one)
                    # ffb_stop_mode: "leave" = a running script finishes its session by itself (gear_ffb.py);
                    # "end" = STOP / quit / game gone ends it (scripts that never exit on their own, e.g. SC-FFB)
                    "ffb_dir": "", "ffb_script": "gear_ffb.py", "ffb_args": "", "ffb_python": "py",
                    "ffb_autostart": False, "ffb_stop_mode": "leave",
                    # ffb_kind: "script" = a Python script (the fields above); "program" = a program that runs on its
                    # own and connects to the game itself (e.g. the installed SC FFB app). Program fields:
                    # %VARIABLES% are expanded; quit args = how to ask it to close (empty = end it)
                    "ffb_kind": "script",
                    "ffb_program": "%LOCALAPPDATA%\\Programs\\SC FFB\\SC FFB.exe", "ffb_program_args": "",
                    "ffb_program_log": "%APPDATA%\\SC FFB\\sc-ffb.log", "ffb_program_quit_args": "--quit"}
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
        self.panels = {}                      # cockpit window id -> cockpit.Panel (its browser window)
        self.panel_notes = {}                 # cockpit window id -> why it couldn't open, shown in the row
        self.panel_waiting = False            # waiting for the bridge to serve the page
        self._migrate_panel_display()
        cockpit.migrate_profiles([w["id"] for w in self.layout_windows()[0]], log=self._log_line)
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
        panel_row = tk.Frame(mods, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        panel_row.pack(fill="x", pady=(4, 0))
        self.panel_light = Light(panel_row)
        self.panel_light.pack(side="left", padx=(10, 8), pady=10)
        text = tk.Frame(panel_row, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(text, text="Cockpit windows", font=self.f_big, fg=TEXT, bg=PANEL).pack(anchor="w")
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

        # Stream Deck last: frozen since CIG and Elgato ship an official plugin; few will use ours
        deck_row = tk.Frame(mods, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        deck_row.pack(fill="x", pady=(6, 0))
        self.deck_light = Light(deck_row)
        self.deck_light.pack(side="left", padx=(10, 8), pady=10)
        text = tk.Frame(deck_row, bg=PANEL)
        text.pack(side="left", fill="x", expand=True, pady=6)
        tk.Label(text, text="Stream Deck", font=self.f_big, fg=TEXT, bg=PANEL).pack(anchor="w")
        self.deck_state = tk.Label(text, text="", font=self.f_small, fg=DIM, bg=PANEL, anchor="w", justify="left",
                                   wraplength=300)
        self.deck_state.pack(anchor="w")
        self.plugin_file = find_plugin()
        self.b_deck = flat_button(deck_row, "Turn off", self.toggle_deck, self.f_small, width=8)
        self.b_deck.pack(side="right", padx=(4, 10))
        self.b_plugin = flat_button(deck_row, "Install plugin", self.install_plugin, self.f_small)
        self.b_plugin.pack(side="right", padx=(4, 0))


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
        s = self.store.settings
        direct = ["--direct-buttons"] if s.get("mfd_direct_buttons") else []
        if demo:
            return ["--fake"] + ([] if s.get("deck_enabled", True) else ["--no-deck"]) + direct
        argv = ["--sc-dir", s["sc_dir"], "--channel", s["channel"]] + direct
        if s.get("game_passphrase"):
            argv += ["--passphrase", s["game_passphrase"]]
        if not s.get("deck_enabled", True):
            argv += ["--no-deck"]    # in-process (hub.py): no command line to leak from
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
        threading.Thread(target=self.close_panels, daemon=True).start()   # finding the browsers takes a moment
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
                "python": s.get("ffb_python") or "py", "stop_mode": s.get("ffb_stop_mode") or "leave",
                "kind": s.get("ffb_kind") or "script", "program": s.get("ffb_program") or "",
                "program_args": s.get("ffb_program_args") or "", "program_log": s.get("ffb_program_log") or "",
                "quit_args": s.get("ffb_program_quit_args") or "",
                "passphrase": s.get("game_passphrase") or ""}     # handed over as SC_TELEMETRY_PASSPHRASE

    def start_ffb(self):
        err = self.ffb.start(self.ffb_config())
        if err:
            self._log_line(f"ffb: {err}")

    def toggle_ffb(self):
        if self.ffb.active:
            self.ffb.stop()
        else:
            self.start_ffb()

    # ---------------------------------------------------------------- cockpit windows
    def _migrate_panel_display(self):
        """Before cockpit windows existed, the single panel's display was an app setting. It becomes the display
        of the layout's "cockpit" window (once), so an existing setup keeps opening where it did."""
        s = self.store.settings
        if not s.get("panel_display"):
            return
        size = s.get("panel_size")

        def change(layout):
            win = next((w for w in layout["windows"] if isinstance(w, dict) and w.get("id") == "cockpit"), None)
            if win is not None and not win.get("display"):
                win["display"] = {"device": s["panel_display"], **({"w": size[0], "h": size[1]} if size else {})}
        err = bridge.update_layout(change)
        if err:
            self._log_line(f"cockpit: couldn't move the panel's display into the layout: {err}")
            return
        s.update(panel_display="", panel_size=None)
        try:
            self.store.save()
        except OSError:
            pass
        self._log_line("cockpit: the panel's display is now the \"cockpit\" window's display (cockpit-layout.json)")

    def layout_windows(self):
        """(windows, problem) from the cockpit layout; only windows with a usable id."""
        layout, problem = bridge.load_layout()
        wins = [w for w in layout["windows"] if isinstance(w, dict) and cockpit.WINDOW_ID.match(str(w.get("id", "")))]
        return wins, problem

    def window_titles(self):
        """{id: what the user calls it}: the window's "title" (Rename in Setup), else its id."""
        return {w["id"]: window_title(w) for w in self.layout_windows()[0]}

    def panel_for(self, wid):
        if wid not in self.panels:
            self.panels[wid] = cockpit.Panel(wid, log=self._log_line)
        return self.panels[wid]

    def open_ids(self):
        return [wid for wid, p in self.panels.items() if p.open]

    def _panel_with_start(self):
        if self.store.settings.get("panel_autostart") and not self.open_ids():
            self.open_panels()

    def toggle_panel(self):
        if self.open_ids():
            threading.Thread(target=self.close_panels, daemon=True).start()
        else:
            self.open_panels()

    def close_panels(self, only=None):
        """Close every cockpit window (or one): also ones a previous run of the app left open."""
        wins, _ = self.layout_windows()
        ids = {w["id"] for w in wins} | set(self.panels)
        procs = cockpit.browser_processes()
        for wid in ids if only is None else [only]:
            self.panel_for(wid).close(procs)

    def open_panels(self, only=None, adjust=False):
        """Open the cockpit windows (or one; adjust=True reopens it in adjust mode) once the bridge serves the page."""
        if self.panel_waiting:
            return
        wins, problem = self.layout_windows()
        if problem:
            self._log_line(f"cockpit: {problem}")
        if only is not None:
            wins = [w for w in wins if w["id"] == only]
        displays = cockpit.list_displays()
        todo = []
        for w in wins:
            if not adjust and self.panel_for(w["id"]).open:
                continue
            d, note = cockpit.window_display(displays, w)
            self.panel_notes[w["id"]] = note or ""
            if note:
                self._log_line(f"cockpit window {w['id']}: {note}")
            if d is not None:
                todo.append((w["id"], d))
        if not todo:
            return
        self.panel_waiting = True
        probe = f"http://127.0.0.1:{PORT}/mfd/layout.json"

        def work():
            try:
                for _ in range(40):                       # up to ~20 s: START may still be connecting
                    try:
                        with urllib.request.urlopen(probe, timeout=1) as r:
                            if r.status == 200:
                                break
                    except OSError:
                        pass
                    time.sleep(0.5)
                else:
                    for wid, _d in todo:
                        self.panel_notes[wid] = "the bridge isn't serving the page - START or DEMO first"
                    return
                for wid, d in todo:
                    p = self.panel_for(wid)
                    if adjust:
                        p.close()                         # reopen it in adjust mode
                    err = p.show(cockpit.window_url(PORT, wid, adjust), d)
                    self.panel_notes[wid] = err or self.panel_notes.get(wid, "")
                    if err:
                        self._log_line(f"cockpit window {wid}: {err}")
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

    def toggle_deck(self):
        """Stream Deck module on / off. Off: the hub turns our plugin away and stops nagging about it."""
        s = self.store.settings
        s["deck_enabled"] = not s.get("deck_enabled", True)
        try:
            self.store.save()
        except OSError as e:
            self._log_line(f"couldn't save the Stream Deck setting: {e}")
        self._log_line(f"Stream Deck module turned {'on' if s['deck_enabled'] else 'off'}")
        if self.hub.running and bridge.hub["mode"] in ("game", "demo"):
            self._log_line("restarting the bridge to use it")
            self._restart(self._argv(demo=bridge.hub["mode"] == "demo"))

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
        self.ffb.stop(wait=True)                   # "leave": left to finish its session; "end": ended / closed now
        self.close_panels()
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
        if running and h["mode"] == "game" and h.get("auth"):
            light.set(RED); value.configure(text="PASSPHRASE")
        elif running and h["mode"] == "game" and h.get("quiet"):
            light.set(AMBER); value.configure(text="NO DATA")
        elif running and h["mode"] == "game":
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
        self.hint.configure(text=self._hint(running, h),
                            fg=RED if (h["error"] and not running) or (running and h.get("auth")) else DIM)

        deck_on = self.store.settings.get("deck_enabled", True)
        self.b_deck.configure(text="Turn off" if deck_on else "Turn on", state="disabled" if self.busy else "normal")
        self.b_plugin.configure(state="normal" if deck_on and self.plugin_file else "disabled")
        installed = winsys.streamdeck_plugin_installed(PLUGIN_ID)
        if not deck_on:
            self.deck_light.set(OFF)
            self.deck_state.configure(text="off - the hub doesn't serve its Stream Deck plugin "
                                           "(Turn on to use it again)")
        elif running and h["decks"]:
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
        open_ids = self.open_ids()
        titles = self.window_titles() if open_ids or any(self.panel_notes.values()) else {}
        notes = "; ".join(f"{titles.get(k, k)}: {v}" for k, v in self.panel_notes.items() if v and k not in open_ids)
        if self.panel_waiting:
            self.panel_light.set(AMBER)
            self.panel_state.configure(text="opening (waiting for the bridge)...")
        elif open_ids:
            self.panel_light.set(AMBER if notes else GREEN)
            self.panel_state.configure(text="open: " + ", ".join(titles.get(k, k) for k in open_ids) + (f" - {notes}" if notes else ""))
        else:
            self.panel_light.set(AMBER if notes else OFF)
            self.panel_state.configure(text=notes or (
                "closed" + (" - opens with START / DEMO" if s.get("panel_autostart") else "")))
        self.b_panel.configure(text="Close" if open_ids else "Open",
                               state="disabled" if self.panel_waiting else "normal")

        f = self.ffb
        colour = {"running": GREEN, "waiting": AMBER, "retry": AMBER, "closed": AMBER, "error": RED}.get(f.state, OFF)
        if f.alive and not f.active:
            colour = AMBER                                   # stopped, but the script still finishes its session
        self.ffb_light.set(colour)
        if f.state == "waiting" and f.kind == "script" and not self.hub.running:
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
        if h.get("auth") == "missing":
            return ("Star Citizen wants its telemetry passphrase: in SC, Options > FOIP > Game Telemetry Passphrase "
                    "(click it to copy), then Settings > Game passphrase > Paste.")
        if h.get("auth") == "wrong":
            return ("Star Citizen refused the passphrase (changed or regenerated?). Copy it again in SC: Options > FOIP, "
                    "then Settings > Game passphrase > Paste.")
        if h["game"] == "no-game":
            return ("Waiting for Star Citizen. In the game: Options > Comms, FOIP, VR & Head Tracking > Game Telemetry on, "
                    "and its passphrase pasted in Settings. This can stay running.")
        if h.get("quiet"):
            return ("Connected, but Star Citizen sends no data. Is telemetry turned on in the game? "
                    "Options > Comms, FOIP, VR & Head Tracking > Game Telemetry on (and Game Telemetry Actions "
                    "for key presses). This keeps trying - no need to restart.")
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
    """How force feedback runs: a Python script (started per game session) or a program that connects to the game
    itself (e.g. the installed SC FFB app)."""

    def __init__(self, app):
        self.app = app
        s = app.store.settings
        cfg = app.ffb_config()
        w = self.w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Force feedback")
        w.transient(app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small

        tk.Label(w, text="RUN", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=10)
        self.kind = tk.StringVar(value="program" if s.get("ffb_kind") == "program" else "script")
        for value, text in (("script", "Python script"), ("program", "Program")):
            tk.Radiobutton(row, text=text, value=value, variable=self.kind, command=self.show_kind, font=f, fg=TEXT,
                           bg=BG, highlightthickness=0, selectcolor=PANEL, activebackground=BG,
                           activeforeground=TEXT).pack(side="left", padx=(0, 12))
        self.body = tk.Frame(w, bg=BG)
        self.body.pack(fill="x")

        def entry(parent, label, value, browse=None):
            tk.Label(parent, text=label, font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
            row = tk.Frame(parent, bg=BG)
            row.pack(fill="x", padx=14)
            var = tk.StringVar(value=value)
            tk.Entry(row, textvariable=var, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT, relief="flat",
                     highlightthickness=1, highlightbackground=LINE, width=52).pack(side="left", ipady=4)
            if browse:
                flat_button(row, "Browse", lambda: browse(var), fs).pack(side="left", padx=(6, 0))
            return var

        def help_text(parent, text):
            tk.Label(parent, text=text, font=fs, fg=DIM, bg=BG, justify="left").pack(anchor="w", padx=14, pady=(10, 0))

        sf = self.script_frame = tk.Frame(self.body, bg=BG)
        self.dir = entry(sf, "FFB FOLDER (e.g. your starcitizen-moza-ffb copy)", cfg["dir"], self.browse)
        self.script = entry(sf, "SCRIPT", cfg["script"])
        self.args = entry(sf, "EXTRA ARGUMENTS (optional)", cfg["args"])
        self.python = entry(sf, "PYTHON COMMAND", cfg["python"])
        row = tk.Frame(sf, bg=BG)
        row.pack(fill="x", padx=14, pady=(10, 0))
        flat_button(row, "Settings...", self.open_settings, fs).pack(side="left")
        tk.Label(row, text="strengths and options in the script's settings.json (SC-FFB)", font=fs, fg=DIM,
                 bg=BG).pack(side="left", padx=(8, 0))
        help_text(sf, "The script runs with the game: started when the game is connected, again for every session.\n"
                      "Not in DEMO. MOZA Cockpit must be running for the base to produce force.\n"
                      "gear_ffb.py ends by itself when the game closes, so it is never stopped mid-session.\n"
                      "SC-FFB's bridge.py keeps waiting for the next game instead: tick \"End the script\" for it.")

        pf = self.program_frame = tk.Frame(self.body, bg=BG)
        self.program = entry(pf, "PROGRAM (e.g. the installed SC FFB app)", s.get("ffb_program") or "",
                             self.browse_program)
        self.program_args = entry(pf, "EXTRA ARGUMENTS (optional)", s.get("ffb_program_args") or "")
        self.program_log = entry(pf, "LOG FILE (optional - its new lines show in the hub's log)",
                                 s.get("ffb_program_log") or "", self.browse_log)
        self.quit_args = entry(pf, "CLOSE ARGUMENTS (how to ask it to close; empty = end it)",
                               s.get("ffb_program_quit_args") or "")
        help_text(pf, "The program runs on its own and connects to the game itself. The hub starts it with START (if\n"
                      "ticked) and closes it on STOP. If you quit it from its own tray icon, the hub leaves it closed.\n"
                      "%LOCALAPPDATA% and %APPDATA% in a path are filled in when it starts.\n"
                      "Don't run it together with a Python force feedback script: both drive the same base.")

        self.autostart = tk.BooleanVar(value=bool(s.get("ffb_autostart")))
        self.end_it = tk.BooleanVar(value=s.get("ffb_stop_mode") == "end")
        tk.Checkbutton(w, text="Start force feedback with START", variable=self.autostart, font=f, fg=TEXT, bg=BG,
                       selectcolor=PANEL, highlightthickness=0, activebackground=BG, activeforeground=TEXT
                       ).pack(anchor="w", padx=10, pady=(8, 0))
        self.end_box = tk.Checkbutton(w, text="", variable=self.end_it, font=f, fg=TEXT, bg=BG, selectcolor=PANEL,
                                      highlightthickness=0, activebackground=BG, activeforeground=TEXT)
        self.end_box.pack(anchor="w", padx=10)
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        self.note = tk.Label(row, text="", font=fs, fg=DIM, bg=BG)
        self.note.pack(side="left")
        flat_button(row, "Save", self.save, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)
        self.show_kind()

    def open_settings(self):
        folder = self.dir.get().strip()
        try:
            form = ffbsettings.load(folder, self.args.get().strip())
        except ValueError as e:
            self.note.configure(text=str(e), fg=RED)
            return
        self.note.configure(text="")
        FfbSettings(self.app, form, parent=self.w)

    def show_kind(self):
        program = self.kind.get() == "program"
        (self.script_frame if program else self.program_frame).pack_forget()
        (self.program_frame if program else self.script_frame).pack(fill="x")
        self.end_box.configure(text="Close it on STOP / quit" if program else
                               "End the script on STOP / quit and when the game closes (needed for SC-FFB)")

    def browse(self, var):
        d = filedialog.askdirectory(parent=self.w, initialdir=var.get() or "C:\\")
        if d:
            var.set(os.path.normpath(d))

    def _browse_file(self, var, title, types):
        current = os.path.expandvars(var.get().strip())
        start = os.path.dirname(current) if current else ""
        path = filedialog.askopenfilename(parent=self.w, title=title, filetypes=types,
                                          initialdir=start if os.path.isdir(start) else None)
        if path:
            var.set(os.path.normpath(path))

    def browse_program(self, var):
        self._browse_file(var, "Force feedback program", [("Programs", "*.exe"), ("All files", "*.*")])

    def browse_log(self, var):
        self._browse_file(var, "Its log file", [("Log files", "*.log *.txt"), ("All files", "*.*")])

    def save(self):
        s = self.app.store.settings
        kind = self.kind.get()
        if kind == "program":
            program = self.program.get().strip()
            if not os.path.isfile(os.path.expandvars(program)):
                self.note.configure(text="program not found", fg=RED)
                return
            s.update(ffb_kind="program", ffb_program=program, ffb_program_args=self.program_args.get().strip(),
                     ffb_program_log=self.program_log.get().strip(),
                     ffb_program_quit_args=self.quit_args.get().strip())
        else:
            d, script = self.dir.get().strip(), self.script.get().strip() or "gear_ffb.py"
            if not os.path.isfile(os.path.join(d, script)):
                self.note.configure(text=f"{script} not found in that folder", fg=RED)
                return
            default_dir = os.path.join(os.path.dirname(APP_DIR), "starcitizen-moza-ffb")
            s.update(ffb_kind="script", ffb_dir="" if os.path.normcase(d) == os.path.normcase(default_dir) else d,
                     ffb_script=script, ffb_args=self.args.get().strip(),
                     ffb_python=self.python.get().strip() or "py")
        s.update(ffb_autostart=bool(self.autostart.get()), ffb_stop_mode="end" if self.end_it.get() else "leave")
        try:
            self.app.store.save()
        except OSError as e:
            self.note.configure(text=f"couldn't save: {e}", fg=RED)
            return
        runner = self.app.ffb
        if not runner.alive:                            # a running script / program keeps the mode it started with
            runner.stop_mode = s["ffb_stop_mode"]
        if runner.state == "error":
            runner.state, runner.note = "off", ""
        if runner.active and runner.kind != kind:
            self.app._log_line(f"ffb: now set to run a {kind} - Stop, then Start force feedback to switch")
        self.w.destroy()


class FfbSettings:
    """Sliders and fields for the script's settings.json (built from settings.example.json, see ffbsettings.py)."""

    def __init__(self, app, form, parent=None):
        self.app, self.form = app, form
        w = self.w = tk.Toplevel(parent or app.root, bg=BG)
        w.title(f"{APP_NAME} - Force feedback settings")
        w.transient(parent or app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small
        self.vars = {}                                # key -> (item, tk variable)
        where = form["path"] + ("" if form["exists"] else "  (new - starts as a copy of settings.example.json)")
        tk.Label(w, text="SETTINGS FILE", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(w, text=where, font=fs, fg=TEXT, bg=BG, justify="left", wraplength=640).pack(anchor="w", padx=14)
        intro = "Strengths are 0 % (off) to 100 % (full). \"default\" = not in your file yet: the script's own value " \
                "is used until you move it.\nSave changes only what you changed. A running script that is ended on " \
                "STOP restarts at once to use the new values."
        tk.Label(w, text=intro, font=fs, fg=DIM, bg=BG, justify="left", wraplength=640).pack(anchor="w", padx=14, pady=(6, 0))

        fields = [i for i in form["items"] if i["kind"] != "slider"]
        sliders = [i for i in form["items"] if i["kind"] == "slider"]
        if fields:
            tk.Label(w, text="OPTIONS", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
            grid = tk.Frame(w, bg=BG)
            grid.pack(fill="x", padx=14)
            r = 0
            for item in fields:
                if item["help"]:
                    tk.Label(grid, text=item["help"], font=fs, fg=DIM, bg=BG, justify="left", wraplength=620
                             ).grid(row=r, column=0, columnspan=2, sticky="w", pady=(6, 0))
                    r += 1
                tk.Label(grid, text=item["key"], font=f, fg=TEXT if item["in_file"] else DIM, bg=BG, anchor="w",
                         width=18).grid(row=r, column=0, sticky="w")
                var = tk.StringVar(value=str(item["value"]))
                tk.Entry(grid, textvariable=var, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT, relief="flat",
                         highlightthickness=1, highlightbackground=LINE, width=44 if item["kind"] == "text" else 8
                         ).grid(row=r, column=1, sticky="w", pady=1, ipady=2)
                self.vars[item["key"]] = (item, var)
                r += 1

        if sliders:
            tk.Label(w, text="STRENGTHS", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
            notes = []
            first, rest = (sliders[0], sliders[1:]) if sliders[0]["key"] == "master" else (None, sliders)
            if first is not None:
                top = tk.Frame(w, bg=BG)
                top.pack(fill="x", padx=14, pady=(0, 4))
                self._slider(top, first, 0, 0, length=420)
            grid = tk.Frame(w, bg=BG)
            grid.pack(fill="x", padx=14)
            half = (len(rest) + 1) // 2
            for n, item in enumerate(rest):
                self._slider(grid, item, n % half, 0 if n < half else 3, length=160)
                if item["help"]:
                    notes.append(f"{item['key']}: {item['help']}")
            if first is not None and first["help"]:
                notes.insert(0, f"master: {first['help']}")
            if notes:
                tk.Label(w, text="\n".join(notes), font=fs, fg=DIM, bg=BG, justify="left", wraplength=640
                         ).pack(anchor="w", padx=14, pady=(8, 0))

        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        self.note = tk.Label(row, text="", font=fs, fg=DIM, bg=BG, justify="left", wraplength=420)
        self.note.pack(side="left")
        flat_button(row, "Save", self.save, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)

    def _slider(self, grid, item, r, c, length):
        fs = self.app.f_small
        start = int(round(float(item["value"]) * 100))
        var = tk.IntVar(value=start)
        name = tk.Label(grid, text=item["key"], font=self.app.f, fg=TEXT if item["in_file"] else DIM, bg=BG,
                        anchor="w", width=13)
        name.grid(row=r, column=c, sticky="w")
        shown = tk.Label(grid, text="", font=fs, fg=TEXT, bg=BG, width=11, anchor="w")

        def show(*_):
            moved = var.get() != start
            default = not item["in_file"] and not moved
            shown.configure(text=f"{var.get()} %" + ("  default" if default else ""), fg=DIM if default else
                            (GREEN if moved else TEXT))
        scale = tk.Scale(grid, from_=0, to=100, orient="horizontal", variable=var, showvalue=False, length=length,
                         resolution=1, bg=DIM, fg=TEXT, troughcolor=LINE, activebackground=TEXT, width=12,
                         highlightthickness=0, bd=0, sliderrelief="flat", sliderlength=12, command=show)
        scale.grid(row=r, column=c + 1, sticky="w", padx=(4, 4), pady=1)
        shown.grid(row=r, column=c + 2, sticky="w", padx=(0, 16))
        show()
        self.vars[item["key"]] = (item, var, start)

    def changes(self):
        """{key: new value} for what was changed; raises ValueError for a bad number."""
        out = {}
        for key, entry in self.vars.items():
            item, var = entry[0], entry[1]
            if item["kind"] == "slider":
                if var.get() != entry[2]:
                    out[key] = round(var.get() / 100, 2)
                continue
            text = var.get().strip()
            if item["kind"] == "number":
                try:
                    value = int(text) if isinstance(item["default"] if item["default"] is not None else item["value"],
                                                    int) else float(text)
                except ValueError:
                    raise ValueError(f"{key}: \"{text}\" isn't a number") from None
            else:
                value = text
            if value != item["value"]:
                out[key] = value
        return out

    def save(self):
        try:
            changes = self.changes()
        except ValueError as e:
            self.note.configure(text=str(e), fg=RED)
            return
        if not changes and self.form["exists"]:
            self.w.destroy()
            return
        try:
            ffbsettings.save(self.form, changes)
        except (OSError, ValueError) as e:
            self.note.configure(text=f"couldn't save: {e}", fg=RED)
            return
        what = ", ".join(f"{k} {round(v * 100)} %" if isinstance(v, float) and self.vars[k][0]["kind"] == "slider"
                         else f"{k} {v}" for k, v in changes.items()) or "new file"
        self.app._log_line(f"ffb settings saved ({os.path.basename(self.form['path'])}): {what}")
        if not self.app.ffb.restart_script("settings changed"):
            if self.app.ffb.alive:
                self.app._log_line("ffb: the running script picks the new settings up when it next starts")
        self.w.destroy()


TITLE_MAX = 40


def window_title(win):
    """What the user calls a cockpit window: its "title" (any text, Rename in Setup), else its id. The id stays
    fixed: the browser profile folder, the page address and the per-screen settings hang off it."""
    t = win.get("title")
    return t.strip() if isinstance(t, str) and t.strip() else str(win.get("id", ""))


def clean_title(text):
    """A window name as typed: one line, no control characters, up to TITLE_MAX. "" = back to the id."""
    t = "".join(ch for ch in str(text) if ch.isprintable()).strip()
    return t[:TITLE_MAX]


def window_id_for(name, taken):
    """A fixed id for a new window from the name typed: letters, digits, - and _; numbered if it's taken."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", name.strip()).strip("-_")[:20] or "window"
    if not base[0].isalnum():
        base = "w" + base
    wid, n = base, 2
    while wid in taken:
        wid = f"{base}-{n}"
        n += 1
    return wid


PRESETS = (   # (label, screens) for a new cockpit window; no position = fitted, no unit until claimed in Adjust
    ("Two MFDs side by side (systems + flight)",
     [{"id": "L", "set": "systems", "device": ""}, {"id": "R", "set": "flight", "device": ""}]),
    ("One MFD: flight (FLT / IFCS / NAV)", [{"id": "flt", "set": "flight", "device": ""}]),
    ("One MFD: systems (PWR / WPN / ALRT / BIO / GND)", [{"id": "sys", "set": "systems", "device": ""}]),
)


class PanelSetup:
    """The cockpit windows: one browser window per display, each with one or more MFD screens. Changes are saved
    to the cockpit layout at once; screens are placed and MFD units claimed with Adjust (on the window itself)."""

    def __init__(self, app):
        self.app = app
        s = app.store.settings
        w = self.w = tk.Toplevel(app.root, bg=BG)
        w.title(f"{APP_NAME} - Cockpit windows")
        w.transient(app.root)
        w.resizable(False, False)
        f, fs = app.f, app.f_small
        self.displays = cockpit.list_displays()

        tk.Label(w, text="COCKPIT WINDOWS", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(w, text="One window per display. Adjust opens it on its display: drag the screens onto your MFD\n"
                         "bezels and press a button on each MFD to link it. Enter on the window saves, Esc cancels.\n"
                         "Rename gives a window any name you like.",
                 font=fs, fg=DIM, bg=BG, justify="left").pack(anchor="w", padx=14)
        self.rows = tk.Frame(w, bg=BG)
        self.rows.pack(fill="x", padx=14, pady=(8, 0))
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=(8, 0))
        flat_button(row, "Add window...", lambda: AddWindow(self), fs).pack(side="left")
        flat_button(row, "Identify", self.identify, fs).pack(side="left", padx=6)
        tk.Label(row, text="shows each display's number on it for 3 s", font=fs, fg=DIM, bg=BG).pack(side="left")
        flat_button(row, "Browser folder", self.open_browser_folder, fs).pack(side="right")
        self.note = tk.Label(w, text="", font=fs, fg=DIM, bg=BG, justify="left", wraplength=560)
        self.note.pack(anchor="w", padx=14, pady=(8, 0))

        tk.Label(w, text="OPENING", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        self.autostart = tk.BooleanVar(value=bool(s.get("panel_autostart")))
        tk.Checkbutton(w, text="Open the cockpit windows with START / DEMO (they close with STOP)", variable=self.autostart,
                       command=self.save_autostart, font=f, fg=TEXT, bg=BG, selectcolor=PANEL, highlightthickness=0,
                       activebackground=BG, activeforeground=TEXT).pack(anchor="w", padx=10)

        tk.Label(w, text="MFD BUTTONS", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        self.direct = tk.BooleanVar(value=bool(s.get("mfd_direct_buttons")))
        tk.Checkbutton(w, text="Read MFD buttons directly (WinWing and other units with more than 32 buttons)",
                       variable=self.direct, command=self.save_direct, font=f, fg=TEXT, bg=BG, selectcolor=PANEL,
                       highlightthickness=0, activebackground=BG, activeforeground=TEXT).pack(anchor="w", padx=10)
        tk.Label(w, text="The browser only sees the first 32 buttons of a unit. With this on, the app reads the units\n"
                         "itself (nothing to install or remap). Off: the browser reads them, as before (Cougars).",
                 font=fs, fg=DIM, bg=BG, justify="left").pack(anchor="w", padx=14)
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        flat_button(row, "Close", w.destroy, f).pack(side="right")
        self.build_rows()

    def title(self, wid):
        return self.app.window_titles().get(wid, wid)

    def say(self, text, colour=DIM):
        self.note.configure(text=text, fg=colour)

    def build_rows(self):
        for child in self.rows.winfo_children():
            child.destroy()
        f, fs = self.app.f, self.app.f_small
        wins, problem = self.app.layout_windows()
        self.locked = bool(problem)
        if problem:
            self.say(problem + " - the windows can't be changed here until it's fixed or deleted.", RED)
        if not wins:
            tk.Label(self.rows, text="No cockpit windows yet - Add window...", font=f, fg=DIM, bg=BG).grid(row=0, column=0, sticky="w")
        names = [cockpit.describe(d) for d in self.displays]
        for i, win in enumerate(wins):
            wid = win["id"]
            d, dnote = cockpit.window_display(self.displays, win)
            screens = [x for x in win.get("screens", []) if isinstance(x, dict)]
            sets = ", ".join(str(x.get("set")) for x in screens)
            name, title = win.get("name"), window_title(win)
            tk.Label(self.rows, text=title, font=self.app.f_big, fg=TEXT, bg=BG, anchor="w").grid(row=2 * i, column=0, sticky="w", pady=(6, 0))
            choice = tk.StringVar(value=cockpit.describe(d) if d else "(choose a display)")
            menu = tk.OptionMenu(self.rows, choice, *(names or ["(no displays found)"]),
                                 command=lambda label, wid=wid: self.set_display(wid, label))
            menu.configure(font=fs, fg=TEXT, bg=PANEL, activebackground=LINE, activeforeground=TEXT, relief="flat",
                           highlightthickness=1, highlightbackground=LINE, width=30)
            menu["menu"].configure(font=fs, fg=TEXT, bg=PANEL, activebackground=LINE)
            menu.grid(row=2 * i, column=1, sticky="w", padx=(10, 0), pady=(6, 0))
            b1 = flat_button(self.rows, "Adjust", lambda wid=wid: self.adjust(wid), fs)
            b1.grid(row=2 * i, column=2, padx=(8, 0), pady=(6, 0))
            b3 = flat_button(self.rows, "Rename...", lambda wid=wid: RenameWindow(self, wid), fs)
            b3.grid(row=2 * i, column=3, padx=(4, 0), pady=(6, 0))
            b2 = flat_button(self.rows, "Remove", lambda wid=wid: self.remove(wid), fs)
            b2.grid(row=2 * i, column=4, padx=(4, 0), pady=(6, 0))
            if self.locked:
                for b in (menu, b1, b2, b3):
                    b.configure(state="disabled")
            info = (f"{len(screens)} screen{'s' if len(screens) != 1 else ''}: {sets or '-'}" + (f"  ·  {name}" if name else "")
                    + (f"  ·  id {wid}" if title != wid else ""))
            if dnote:
                info += f"  ·  {dnote}"
            tk.Label(self.rows, text=info, font=fs, fg=AMBER if dnote else DIM, bg=BG, anchor="w"
                     ).grid(row=2 * i + 1, column=0, columnspan=5, sticky="w")

    def set_display(self, wid, label):
        d = next((x for x in self.displays if cockpit.describe(x) == label), None)
        if d is None:
            return

        def change(layout):
            win = next((x for x in layout["windows"] if isinstance(x, dict) and x.get("id") == wid), None)
            if win is None:
                return f"window {wid} is gone"
            win["display"] = cockpit.display_ref(d)
        err = bridge.update_layout(change)
        if err:
            self.say(err, RED)
        else:
            self.app.panel_notes[wid] = ""
            self.say(f"{self.title(wid)}: display {d['n']}.")
            if self.app.panel_for(wid).open:          # move it there now

                def reopen():                         # no tk calls in here: close, then open (it starts its own thread)
                    self.app.close_panels(only=wid)
                    self.app.open_panels(only=wid)
                threading.Thread(target=reopen, daemon=True).start()
        self.build_rows()

    def adjust(self, wid):
        if not self.app.hub.running:
            self.say("Press START or DEMO first - the window is served by the bridge.", AMBER)
            return
        win = next((x for x in self.app.layout_windows()[0] if x["id"] == wid), None)
        d, dnote = cockpit.window_display(self.displays, win or {})
        if d is None:
            self.say(f"{self.title(wid)}: {dnote}", AMBER)
            return
        self.app.open_panels(only=wid, adjust=True)
        self.say(f"{self.title(wid)} opens on display {d['n']} in adjust mode. Click that window (on a bezel rig: a spot "
                 "outside the screens), then follow the screen. Enter saves, Esc cancels.", GREEN)

    def remove(self, wid):
        title = self.title(wid)                   # before it's gone from the layout
        if not messagebox.askyesno(APP_NAME, f"Remove the cockpit window \"{title}\"?\n\nIts screen positions and "
                                             "linked MFDs are forgotten. This can't be undone.", parent=self.w):
            return
        err = bridge.update_layout(lambda layout: layout.update(
            windows=[x for x in layout["windows"] if not (isinstance(x, dict) and x.get("id") == wid)]))
        if err:
            self.say(err, RED)
            return
        threading.Thread(target=self.app.close_panels, kwargs={"only": wid}, daemon=True).start()
        self.app.panel_notes.pop(wid, None)
        self.app._log_line(f"cockpit window {wid} removed")
        self.say(f"{title} removed.")
        self.build_rows()

    def open_browser_folder(self):
        """The windows' browser profiles (one folder per window): safe to delete while the windows are closed."""
        os.makedirs(cockpit.browser_root(), exist_ok=True)
        winsys.open_path(cockpit.browser_root())

    def save_autostart(self):
        self.app.store.settings["panel_autostart"] = bool(self.autostart.get())
        try:
            self.app.store.save()
        except OSError as e:
            self.say(f"couldn't save: {e}", RED)

    def save_direct(self):
        on = bool(self.direct.get())
        self.app.store.settings["mfd_direct_buttons"] = on
        try:
            self.app.store.save()
        except OSError as e:
            self.say(f"couldn't save: {e}", RED)
            return
        self.app._log_line(f"direct MFD buttons turned {'on' if on else 'off'}")
        if self.app.hub.running and bridge.hub["mode"] in ("game", "demo"):
            self.say("Restarting the bridge to use it - open windows reconnect by themselves.", GREEN)
            self.app._restart(self.app._argv(demo=bridge.hub["mode"] == "demo"))
        else:
            self.say("Used from the next START / DEMO.", GREEN)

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


class AddWindow:
    """New cockpit window: a name, a display and what goes on it."""

    def __init__(self, setup):
        self.setup, app = setup, setup.app
        if setup.locked:
            setup.say("Fix or delete the layout file first.", RED)
            return
        w = self.w = tk.Toplevel(setup.w, bg=BG)
        w.title(f"{APP_NAME} - Add a cockpit window")
        w.transient(setup.w)
        w.resizable(False, False)
        f, fs = app.f, app.f_small
        taken = {x["id"] for x in app.layout_windows()[0]}
        n = 1
        while f"window-{n}" in taken:
            n += 1
        tk.Label(w, text="NAME (any text, e.g. Left monitor)", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        self.name = tk.StringVar(value="cockpit" if "cockpit" not in taken else f"window-{n}")
        tk.Entry(w, textvariable=self.name, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT, relief="flat",
                 highlightthickness=1, highlightbackground=LINE, width=26).pack(anchor="w", padx=14, ipady=4)
        tk.Label(w, text="DISPLAY", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        used = {(x.get("display") or {}).get("device") for x in app.layout_windows()[0] if isinstance(x.get("display"), dict)}
        free = [d for d in setup.displays if d["id"] not in used and not d["primary"]]
        self.display = tk.StringVar(value=(free or setup.displays or [{"id": ""}])[0]["id"])
        if not setup.displays:
            tk.Label(w, text="(the display list needs Windows)", font=f, fg=DIM, bg=BG).pack(anchor="w", padx=14)
        for d in setup.displays:
            tk.Radiobutton(w, text=cockpit.describe(d) + ("  - has a window" if d["id"] in used else ""), value=d["id"],
                           variable=self.display, font=f, fg=TEXT, bg=BG, highlightthickness=0, selectcolor=PANEL,
                           activebackground=BG, activeforeground=TEXT).pack(anchor="w", padx=10)
        tk.Label(w, text="ON THIS DISPLAY", font=fs, fg=LABEL, bg=BG).pack(anchor="w", padx=14, pady=(12, 2))
        self.preset = tk.IntVar(value=0)
        for i, (label, _screens) in enumerate(PRESETS):
            tk.Radiobutton(w, text=label, value=i, variable=self.preset, font=f, fg=TEXT, bg=BG, highlightthickness=0,
                           selectcolor=PANEL, activebackground=BG, activeforeground=TEXT).pack(anchor="w", padx=10)
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        self.note = tk.Label(row, text="", font=fs, fg=RED, bg=BG)
        self.note.pack(side="left")
        flat_button(row, "Add", self.add, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)

    def add(self):
        title = clean_title(self.name.get())
        if not title:
            self.note.configure(text="give the window a name")
            return
        wid = window_id_for(title, {x["id"] for x in self.setup.app.layout_windows()[0]})
        d = next((x for x in self.setup.displays if x["id"] == self.display.get()), None)
        label, screens = PRESETS[self.preset.get()]

        def change(layout):
            if any(isinstance(x, dict) and x.get("id") == wid for x in layout["windows"]):
                return f"there is already a window called {wid}"
            win = {"id": wid, "name": label, "screens": json.loads(json.dumps(screens))}
            if title != wid:
                win["title"] = title
            if d is not None:
                win["display"] = cockpit.display_ref(d)
            layout["windows"].append(win)
        err = bridge.update_layout(change)
        if err:
            self.note.configure(text=err)
            return
        self.setup.app._log_line(f"cockpit window {title} added ({label})" + (f", id {wid}" if title != wid else ""))
        self.setup.say(f"{title} added. Click Adjust to place its screens and link your MFDs.", GREEN)
        self.setup.build_rows()
        self.w.destroy()


class RenameWindow:
    """A cockpit window's name in Setup and the app (any text). Its id, and so its browser profile, page address and
    saved screen settings, stay as they are."""

    def __init__(self, setup, wid):
        self.setup, self.wid, app = setup, wid, setup.app
        if setup.locked:
            setup.say("Fix or delete the layout file first.", RED)
            return
        w = self.w = tk.Toplevel(setup.w, bg=BG)
        w.title(f"{APP_NAME} - Rename a cockpit window")
        w.transient(setup.w)
        w.resizable(False, False)
        f, fs = app.f, app.f_small
        tk.Label(w, text=f"NAME (any text; the window keeps its id \"{wid}\")", font=fs, fg=LABEL, bg=BG
                 ).pack(anchor="w", padx=14, pady=(12, 2))
        self.name = tk.StringVar(value=setup.title(wid))
        e = tk.Entry(w, textvariable=self.name, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT, relief="flat",
                     highlightthickness=1, highlightbackground=LINE, width=34)
        e.pack(anchor="w", padx=14, ipady=4)
        e.select_range(0, "end")
        e.focus_set()
        e.bind("<Return>", lambda _e: self.save())
        e.bind("<Escape>", lambda _e: w.destroy())
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14, pady=14)
        self.note = tk.Label(row, text="Empty: back to the id.", font=fs, fg=DIM, bg=BG)
        self.note.pack(side="left")
        flat_button(row, "Save", self.save, f, fg=GREEN).pack(side="right")
        flat_button(row, "Cancel", w.destroy, f).pack(side="right", padx=6)

    def save(self):
        wid, title = self.wid, clean_title(self.name.get())

        def change(layout):
            win = next((x for x in layout["windows"] if isinstance(x, dict) and x.get("id") == wid), None)
            if win is None:
                return f"window {wid} is gone"
            if title and title != wid:
                win["title"] = title
            else:
                win.pop("title", None)
        err = bridge.update_layout(change)
        if err:
            self.note.configure(text=err, fg=RED)
            return
        shown = title or wid
        self.setup.app._log_line(f"cockpit window {wid} renamed: {shown}")
        self.setup.say(f"Renamed: {shown}.", GREEN)
        self.setup.build_rows()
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

        label("GAME PASSPHRASE (Star Citizen 5.0: Options > FOIP > Game Telemetry Passphrase)")
        row = tk.Frame(w, bg=BG)
        row.pack(fill="x", padx=14)
        self.passphrase = tk.StringVar(value=s.get("game_passphrase", ""))
        self.pp_entry = tk.Entry(row, textvariable=self.passphrase, font=f, fg=TEXT, bg=PANEL, insertbackground=TEXT,
                                 relief="flat", highlightthickness=1, highlightbackground=LINE, width=40, show="\u2022")
        self.pp_entry.pack(side="left", ipady=4)
        flat_button(row, "Paste", self.paste_passphrase, fs).pack(side="left", padx=(6, 0))
        self.pp_show = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="show", variable=self.pp_show, command=self._show_passphrase, font=fs, fg=TEXT, bg=BG,
                       selectcolor=PANEL, highlightthickness=0, activebackground=BG, activeforeground=TEXT
                       ).pack(side="left", padx=(6, 0))
        tk.Label(w, text="Leave empty for Star Citizen 4.x. If you regenerate it in the game, paste the new one here.",
                 font=fs, fg=DIM, bg=BG).pack(anchor="w", padx=14, pady=(2, 0))

        label("STARTING")
        self.autostart = tk.BooleanVar(value=bool(s.get("autostart_bridge")))
        self.with_windows = tk.BooleanVar(value=winsys.start_with_windows())
        for text, var, ok in (("Start the bridge when the app opens", self.autostart, True),
                              ("Start the app with Windows (minimised)", self.with_windows, winsys.IS_WINDOWS)):
            tk.Checkbutton(w, text=text, variable=var, font=f, fg=TEXT, bg=BG, selectcolor=PANEL, highlightthickness=0,
                           activebackground=BG, activeforeground=TEXT, disabledforeground=OFF,
                           state="normal" if ok else "disabled").pack(anchor="w", padx=10)

        label("STAR CITIZEN 4.x TELEMETRY SWITCH (not needed on 5.0)")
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

    def paste_passphrase(self):
        try:
            text = self.w.clipboard_get()
        except tk.TclError:
            self.note.configure(text="the clipboard is empty", fg=AMBER)
            return
        self.passphrase.set(text.strip())

    def _show_passphrase(self):
        self.pp_entry.configure(show="" if self.pp_show.get() else "\u2022")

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
        self.telem_note.configure(text=note or "Only Star Citizen 4.x used this (a setting for your Windows user). "
                                               "5.0 has its own switch in the game, so you can Disable this.")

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
        passphrase = self.passphrase.get().strip()
        changed = ((s["sc_dir"], s["channel"], s.get("game_passphrase", ""))
                   != (self.sc_dir.get().strip(), self.channel.get(), passphrase))
        s.update(sc_dir=self.sc_dir.get().strip() or keys.SC_DIR_DEFAULT, channel=self.channel.get(),
                 game_passphrase=passphrase, autostart_bridge=bool(self.autostart.get()))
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

        notes = ("Built with AI assistance. The code was written with the help of Claude (Anthropic); design, "
                 "decisions and testing on real hardware are the author's.\n\n"
                 "Free software under the GNU GPL, version 3 or later, with additional terms (keep the "
                 "attribution \"SC Telemetry Hub by pinadesign\" and the link to pinadesign.jp) - see LICENSE, "
                 "NOTICE.md and THIRD_PARTY_NOTICES.md next to the app. No warranty.\n\n"
                 "Not affiliated with Cloud Imperium Games or Elgato. Star Citizen is a trademark of "
                 "Cloud Imperium Games; Stream Deck is a trademark of Elgato.\n\n"
                 "Special thanks to SpartanWolf723, whose early unofficial research into the game's telemetry "
                 "(github.com/SpartanWolf723/sc-telemetry-api) helped get this project started. The telemetry "
                 "schema itself is read from your own copy of Star Citizen.")
        tk.Label(w, text=notes, font=app.f_small, fg=DIM, bg=BG, justify="left", wraplength=420
                 ).pack(pady=(14, 0), **pad)
        tk.Label(w, text=f"Settings, log and recordings: {app.store.dir}", font=app.f_small, fg=DIM, bg=BG,
                 justify="left", wraplength=420).pack(pady=(10, 0), **pad)
        flat_button(w, "Close", w.destroy, app.f).pack(anchor="e", padx=18, pady=16)


# ------------------------------------------------------------------ self-test (release build)
def selftest(out_path):
    """Start the bridge in demo mode without a window, check frames flow, the MFD page is served and the
    callout sounds are there, stop it, report. (The release build runs this with the mfd folder next to the exe,
    as the zip ships it.)"""
    lines = []
    bridge.log_sinks.append(lines.append)
    h, ok = hubmod.Hub(), False
    try:
        lines.append("schema: read from the game's StarCitizen.exe when it connects (none ships with the app)")
        h.start(["--fake", "--port", "8799"])
        for _ in range(50):
            time.sleep(0.2)
            if bridge.hub["fps"] > 5:
                break
        lines.append(f"fps {bridge.hub['fps']:.1f}")
        page = os.path.isfile(os.path.join(bridge.MFD_DIR, "mfd-live.html"))
        wavs = len(glob.glob(os.path.join(bridge.MFD_DIR, "callouts", "*.wav")))
        lines.append(f"mfd folder {bridge.MFD_DIR}: page {'found' if page else 'MISSING'}, {wavs} callout sounds")
        served = False
        try:
            with urllib.request.urlopen("http://127.0.0.1:8799/mfd/", timeout=3) as r:
                served = r.status == 200 and b"<html" in r.read(4096).lower()
        except OSError as e:
            lines.append(f"page request failed: {e}")
        lines.append(f"MFD page served over http: {served}")
        ok = (bridge.hub["running"] and bridge.hub["fps"] > 5
              and page and wavs > 0 and served)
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
