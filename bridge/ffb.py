"""Force feedback for the app: keeps the FFB script (e.g. starcitizen-moza-ffb's gear_ffb.py) running per game session.

The same rules as the ffb-runner.ps1 launcher script:
  - wait until the game's telemetry is up (here: the bridge says it's connected), then start the script;
  - when the script ends after a session, wait for the next one; when it ends within FAST_EXIT_S (MOZA Cockpit
    not running, a setup problem), say so and try again after RETRY_S;
  - the script is NEVER killed: stopping only means "start no new ones". A running script ends by itself when the
    game closes and releases the stick cleanly (killing it would skip the MOZA cleanup).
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


def other_ffb_pids(script):
    """Python processes running this script that the runner didn't start (Windows; [] elsewhere)."""
    if not IS_WINDOWS:
        return []
    name = os.path.basename(script).replace("'", "")
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'python.exe','py.exe','pythonw.exe' -and "
          f"$_.CommandLine -like '*{name}*' }} | ForEach-Object {{ $_.ProcessId }}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    return [int(x) for x in r.stdout.split() if x.strip().isdigit()]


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
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(dict(cfg),), name="ffb", daemon=True)
        self._thread.start()
        return None

    def stop(self):
        """Start no new script. A running one is left to finish its session."""
        if self._thread is None:
            return
        self._stop.set()
        if self.script_running:
            self.note = "script still running - it ends with the game session"
            self.log("ffb: runner stopped; the script is left running so it can release the stick cleanly")
        else:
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
        while True:
            done = self.proc.poll() is not None
            pos = self._forward(pos)
            if done:
                break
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
