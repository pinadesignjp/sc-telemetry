"""Force feedback for the app: keeps the FFB script (e.g. starcitizen-moza-ffb's gear_ffb.py) running per game session.

The same rules as the ffb-runner.ps1 launcher script:
  - wait until the game's telemetry is up (here: the bridge says it's connected), then start the script;
  - when the script ends after a session, wait for the next one; when it ends within FAST_EXIT_S (MOZA Cockpit
    not running, a setup problem), say so and try again after RETRY_S;
  - stop_mode "leave" (default, gear_ffb.py): the script is NEVER killed: stopping only means "start no new ones". A
    running script ends by itself when the game closes and releases the stick cleanly (killing it would skip the
    MOZA cleanup).
  - stop_mode "end" (scripts that never exit on their own, e.g. SC-FFB's bridge.py, which keeps waiting for the
    next game): the runner ends the script on STOP / quit, and when the game has been gone for GAME_GONE_S. SC-FFB
    sends every force with a 600 ms lifetime, so the stick is released within 0.6 s even when it is killed.
The script's output goes to a log file (not a pipe), so it can keep writing after the app has quit; new lines are
passed on to the app's log while the runner watches. The script talks to the game directly; the MOZA DLL is never
loaded into the app.
"""
import os
import subprocess
import sys
import threading
import time

IS_WINDOWS = sys.platform == "win32"
FAST_EXIT_S = 10      # ended sooner than this = a problem, not a finished session
RETRY_S = 30          # wait before trying again after a fast exit
NEXT_S = 5            # pause after a normal end before waiting for the next session
GAME_GONE_S = 20      # stop_mode "end": game gone this long = session over, end the script
PYTHONS = ("python.exe", "py.exe", "pythonw.exe")


def _processes():
    """[(pid, parent pid, name, command line)] for every process (Windows; [] elsewhere)."""
    if not IS_WINDOWS:
        return []
    ps = ("Get-CimInstance Win32_Process | ForEach-Object { "
          "\"$($_.ProcessId)`t$($_.ParentProcessId)`t$($_.Name)`t$($_.CommandLine)\" }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t", 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit():
            out.append((int(parts[0]), int(parts[1]), parts[2], parts[3]))
    return out


def other_ffb_pids(script):
    """Python processes running this script that the runner didn't start (Windows; [] elsewhere).
    The app's own process tree is skipped: the hub's own bridge may be a 'bridge.py' too (SC-FFB's main script has
    the same name), and must never count as 'already running outside the app'."""
    procs = _processes()
    name = os.path.basename(script).lower()
    children = {}
    for pid, ppid, _, _ in procs:
        children.setdefault(ppid, []).append(pid)
    mine, todo = set(), [os.getpid()]
    while todo:                                           # this app and everything it started
        pid = todo.pop()
        if pid not in mine:
            mine.add(pid)
            todo += children.get(pid, [])
    return [pid for pid, _, exe, cmd in procs
            if exe.lower() in PYTHONS and name in cmd.lower() and pid not in mine]


def end_process_tree(pid):
    """Hard-stop a script and its children (a venv python.exe starts the real interpreter as a child)."""
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        os.kill(pid, 15)


class FfbRunner:
    def __init__(self, game_up, log=print, log_path=None):
        self.game_up = game_up            # callable: is the game's telemetry up right now?
        self.log = log
        self.log_path = log_path          # where the script's output goes
        self.state = "off"                # off / waiting / running / retry / error
        self.note = ""
        self.proc = None
        self._stop = threading.Event()
        self._thread = None
        self.stop_mode = "leave"

    @property
    def active(self):
        """The runner is watching (it may be waiting for the game)."""
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    @property
    def script_running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, cfg):
        """cfg: dir, script, args, python. Returns an error text or None."""
        if self._thread is not None and self._thread.is_alive():
            self._stop.clear()            # still watching a running script (stopped, then START again): carry on
            if self.script_running:
                self.state, self.note = "running", f"{cfg['script']} running (PID {self.proc.pid})"
            return None
        path = os.path.join(cfg["dir"], cfg["script"])
        if not os.path.isfile(path):
            self.state, self.note = "error", f"can't find {cfg['script']} in {cfg['dir']} - see Setup"
            return self.note
        self.stop_mode = cfg.get("stop_mode") or "leave"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(dict(cfg),), name="ffb", daemon=True)
        self._thread.start()
        return None

    def stop(self):
        """Start no new script. A running one is left to finish its session."""
        if self._thread is None:
            return
        self._stop.set()
        if self.script_running and self.stop_mode == "end":
            self._end_script("stopped")
        elif self.script_running:
            self.note = "script still running - it ends with the game session"
            self.log("ffb: runner stopped; the script is left running so it can release the stick cleanly")
        else:
            self.state, self.note = "off", ""

    def _end_script(self, why):
        proc = self.proc
        if proc is not None and proc.poll() is None:
            self.log(f"ffb: {why} - ending the script (PID {proc.pid}); its forces fade within 0.6 s")
            end_process_tree(proc.pid)
        self.state, self.note = "off", ""

    # ---------------------------------------------------------------- the loop
    def _wait(self, seconds):
        """Sleep, but wake up for stop(). True = stop was asked."""
        return self._stop.wait(seconds)

    def _run(self, cfg):
        said_waiting = False
        while not self._stop.is_set():
            if not self.game_up():
                if not said_waiting:
                    self.state, self.note = "waiting", "waiting for the game"
                    said_waiting = True
                if self._wait(1):
                    break
                continue
            said_waiting = False
            others = other_ffb_pids(cfg["script"])
            if others:
                self.state = "error"
                self.note = f"{cfg['script']} is already running outside the app (PID {', '.join(map(str, others))})"
                self.log(f"ffb: {self.note} - not starting a second one")
                if self._wait(RETRY_S):
                    break
                continue
            ran = self._run_script(cfg)
            if ran is None:
                break
            if ran < FAST_EXIT_S:
                self.state = "retry"
                self.note = f"{cfg['script']} stopped after {int(ran)} s - see the log (MOZA Cockpit running?); retrying in {RETRY_S} s"
                self.log(f"ffb: {self.note}")
                if self._wait(RETRY_S):
                    break
            else:
                self.log(f"ffb: {cfg['script']} ended - will start it again with the next game session")
                if self._wait(NEXT_S):
                    break
        if not self.script_running:
            self.state, self.note = "off", ""

    def _run_script(self, cfg):
        """Start the script and watch it until it ends. Returns how long it ran, or None if it couldn't start."""
        cmd = [cfg.get("python") or "py", "-u", cfg["script"]] + (cfg.get("args") or "").split()
        out = None
        try:
            if self.log_path:
                out = open(self.log_path, "ab")
                out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(cmd)}\n".encode("utf-8"))
                out.flush()
            start_at = out.tell() if out else 0
            self.proc = subprocess.Popen(cmd, cwd=cfg["dir"], stdout=out or subprocess.DEVNULL,
                                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            self.state, self.note = "error", f"couldn't start {cfg['script']}: {e}"
            self.log(f"ffb: {self.note}")
            if out:
                out.close()
            return None
        self.state, self.note = "running", f"{cfg['script']} running (PID {self.proc.pid})"
        self.log(f"ffb: game is up - started {cfg['script']} (PID {self.proc.pid})")
        started = time.monotonic()
        pos = start_at
        gone_since = None
        while True:
            done = self.proc.poll() is not None
            pos = self._forward(pos)
            if done:
                break
            if self.stop_mode == "end":                      # a script that never exits by itself
                if self.game_up():
                    gone_since = None
                elif gone_since is None:
                    gone_since = time.monotonic()
                elif time.monotonic() - gone_since >= GAME_GONE_S:
                    self._end_script(f"game gone for {GAME_GONE_S} s")
            time.sleep(0.5)
        if out:
            out.close()
        self.proc = None
        return time.monotonic() - started

    def _forward(self, pos):
        """Pass the script's new log lines on to the app's log."""
        if not self.log_path:
            return pos
        try:
            with open(self.log_path, "rb") as f:              # bytes: positions stay exact with CRLF line ends
                f.seek(pos)
                chunk = f.read()
        except OSError:
            return pos
        chunk = chunk[:chunk.rfind(b"\n") + 1]                # keep a half-written line for next time
        for line in chunk.decode("utf-8", errors="replace").splitlines():
            if line.strip():
                self.log(f"ffb: {line}")
        return pos + len(chunk)
