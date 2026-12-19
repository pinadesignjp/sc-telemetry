"""Force feedback for the app: runs the force feedback tool, either a Python script or a program.

kind "script" (e.g. starcitizen-moza-ffb's gear_ffb.py, SC-FFB's bridge.py), the same rules as the ffb-runner.ps1
launcher script:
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

kind "program" (e.g. the installed SC FFB app): a program that runs on its own and connects to the game itself.
  - started on Start / START, not tied to the game: no waiting for the game, no restart per session;
  - already running = left as it is (its own single-instance lock covers second copies);
  - closed from outside (its own tray icon) = the hub leaves it closed until Start is pressed again;
  - stop_mode "end": STOP / quit asks it to close (quit_args, e.g. --quit), then ends it after PROGRAM_QUIT_S;
    "leave": STOP only stops watching it;
  - its own log file (optional) is followed from its current end and passed on to the app's log.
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
PROGRAM_POLL_S = 2    # program mode: how often to check it's still there
PROGRAM_START_S = 10  # program mode: wait this long for a started program to show up
PROGRAM_QUIT_S = 5    # program mode: wait this long after quit_args before ending it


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


def program_pids(program):
    """PIDs of every running process with the program's file name (e.g. "SC FFB.exe"; an Electron app runs
    several). Matched by name only: another program with the same file name elsewhere counts too."""
    name = os.path.basename(program)
    if not name:
        return []
    if IS_WINDOWS:
        try:
            r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"], capture_output=True,
                               text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return []
        pids = []
        for line in r.stdout.splitlines():               # "SC FFB.exe","1234","Console","1","120,000 K"
            parts = [x.strip('"') for x in line.split('","')]
            if len(parts) >= 2 and parts[0].lower() == name.lower() and parts[1].isdigit():
                pids.append(int(parts[1]))
        return pids
    try:                                                 # elsewhere (development): by the first word of the command
        r = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    pids = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and os.path.basename(parts[1]) == name:
            pids.append(int(parts[0]))
    return pids


def end_process_tree(pid):
    """Hard-stop a script and its children (a venv python.exe starts the real interpreter as a child)."""
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        os.kill(pid, 15)


SDK_DEBUG = " | DEBUG | "      # the MOZA SDK's debug lines (about one a second): not copied into the app's log


def child_env(cfg):
    """The environment for the FFB script / program: ours, plus Star Citizen 5.0's telemetry passphrase as
    SC_TELEMETRY_PASSPHRASE (an environment variable, not an argument: never on a command line or in a log)."""
    env = dict(os.environ)
    if cfg.get("passphrase"):
        env["SC_TELEMETRY_PASSPHRASE"] = cfg["passphrase"]
    return env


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
        self.kind = "script"
        self.program = ""                 # program mode: the program's path (expanded)
        self.program_alive = False        # program mode: seen running at the last check
        self._closing = False             # program mode: asking it to close right now
        self._quit_args = []
        self._restart = False             # script mode: ended on purpose to start again at once (new settings)

    @property
    def active(self):
        """The runner is watching (it may be waiting for the game)."""
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    @property
    def script_running(self):
        return self.proc is not None and self.proc.poll() is None

    @property
    def alive(self):
        """The script / program is running (cheap: program mode uses the last check)."""
        return self.program_alive if self.kind == "program" else self.script_running

    def _name(self):
        return os.path.basename(self.program) or "the program"

    def start(self, cfg):
        """cfg: kind, stop_mode; script mode: dir, script, args, python; program mode: program, program_args,
        program_log, quit_args. Returns an error text or None."""
        kind = cfg.get("kind") or "script"
        if self._closing:
            return f"{self._name()} is still closing - try again in a moment"
        if self._thread is not None and self._thread.is_alive():
            if kind != self.kind:
                return f"force feedback is still running as a {self.kind} - stop it first"
            self._stop.clear()            # still watching (stopped, then START again): carry on
            if kind == "program":
                return None
            if self.script_running:
                self.state, self.note = "running", f"{cfg['script']} running (PID {self.proc.pid})"
            return None
        if kind == "program":
            program = os.path.expandvars(cfg.get("program") or "")
            if not os.path.isfile(program):
                self.state, self.note = "error", f"can't find the program {program or '(none set)'} - see Setup"
                return self.note
            self.kind, self.program, self.program_alive = "program", program, False
            self.stop_mode = cfg.get("stop_mode") or "leave"
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run_program, args=(dict(cfg),), name="ffb", daemon=True)
            self._thread.start()
            return None
        self.kind = "script"
        path = os.path.join(cfg["dir"], cfg["script"])
        if not os.path.isfile(path):
            self.state, self.note = "error", f"can't find {cfg['script']} in {cfg['dir']} - see Setup"
            return self.note
        self.stop_mode = cfg.get("stop_mode") or "leave"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(dict(cfg),), name="ffb", daemon=True)
        self._thread.start()
        return None

    def stop(self, wait=False):
        """Start no new script. A running one is left to finish its session (stop_mode "leave") or ended now ("end").
        Program mode: "end" asks the program to close on a helper thread (wait=True: wait for it, e.g. on quit)."""
        if self._thread is None:
            return
        self._stop.set()
        if self.kind == "program":
            if self.stop_mode == "end" and self.program_alive and not self._closing:
                self._closing = True
                t = threading.Thread(target=self._close_program, name="ffb-close", daemon=True)
                t.start()
                if wait:
                    t.join(PROGRAM_QUIT_S + 15)
            elif self.program_alive and not self._closing:
                self.program_alive = False                    # not watched any more: no stale "running"
                self.state, self.note = "off", f"{self._name()} left running (the hub stopped watching it)"
                self.log(f"ffb: stopped watching {self._name()} - it keeps running")
            elif not self._closing:
                self.state, self.note = "off", ""
            return
        if self.script_running and self.stop_mode == "end":
            self._end_script("stopped")
        elif self.script_running:
            self.note = "script still running - it ends with the game session"
            self.log("ffb: runner stopped; the script is left running so it can release the stick cleanly")
        else:
            self.state, self.note = "off", ""

    def restart_script(self, why):
        """Script mode, stop_mode "end": end the running script so it starts again at once (e.g. its settings
        changed). True if it was restarted; False = nothing running, or a "leave" script (never killed mid-session)."""
        if self.kind != "script" or self.stop_mode != "end" or not self.script_running or not self.active:
            return False
        self._restart = True
        self._end_script(why)
        return True

    def _end_script(self, why):
        proc = self.proc
        if proc is not None and proc.poll() is None:
            self.log(f"ffb: {why} - ending the script (PID {proc.pid}); its forces fade within 0.6 s")
            end_process_tree(proc.pid)
        self.state, self.note = "off", ""

    # ---------------------------------------------------------------- program mode
    def _close_program(self):
        """Ask the program to close (quit_args), wait, then end whatever is left of it."""
        name, quit_args = self._name(), self._quit_args
        try:
            self.state, self.note = "running", f"closing {name}..."
            if quit_args:
                self.log(f"ffb: asking {name} to close ({' '.join(quit_args)})")
                try:
                    subprocess.run([self.program] + quit_args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=PROGRAM_QUIT_S + 10,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except (OSError, subprocess.SubprocessError) as e:
                    self.log(f"ffb: couldn't ask {name} to close: {e}")
                end = time.monotonic() + PROGRAM_QUIT_S
                while time.monotonic() < end and program_pids(self.program):
                    time.sleep(0.5)
            left = program_pids(self.program)
            if left:
                self.log(f"ffb: {name} still running - ending it (PID {', '.join(map(str, left))})")
                for pid in left:
                    end_process_tree(pid)
            else:
                self.log(f"ffb: {name} closed")
            self.program_alive = False
            self.state, self.note = "off", ""
        finally:
            self._closing = False

    def _run_program(self, cfg):
        """Start the program if it isn't running, then watch it until stop() or until it's closed from outside."""
        name = self._name()
        self._quit_args = (cfg.get("quit_args") or "").split()
        log_path = os.path.expandvars(cfg.get("program_log") or "")
        pos = None
        if log_path:
            try:
                pos = os.path.getsize(log_path)               # follow from its current end
            except OSError:
                pos = 0                                       # not there yet: from the start once it appears
        pids = program_pids(self.program)
        if pids:
            more = f" + {len(pids) - 1} more" if len(pids) > 1 else ""
            self.log(f"ffb: {name} already running (PID {min(pids)}{more}) - left as it is")
            self.state, self.note = "running", f"{name} running (PID {min(pids)}) - was already running"
        else:
            cmd = [self.program] + (cfg.get("program_args") or "").split()
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                subprocess.Popen(cmd, cwd=os.path.dirname(self.program) or None, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
                                 start_new_session=not IS_WINDOWS, env=child_env(cfg))
            except OSError as e:
                self.state, self.note = "error", f"couldn't start {name}: {e}"
                self.log(f"ffb: {self.note}")
                return
            self.log(f"ffb: started {' '.join(cmd)}")
            self.state, self.note = "waiting", f"starting {name}..."
            end = time.monotonic() + PROGRAM_START_S
            while not pids and time.monotonic() < end:
                if self._wait(0.5):
                    break
                pids = program_pids(self.program)
            if not pids:
                if not self._stop.is_set():
                    self.state, self.note = "error", f"{name} didn't start - see its own log"
                    self.log(f"ffb: {self.note}")
                return
            self.state, self.note = "running", f"{name} running (PID {min(pids)})"
        self.program_alive = True
        while True:
            if log_path:
                pos = self._forward(pos, log_path)
            if self._wait(PROGRAM_POLL_S):
                break                                         # stop(): it decides whether to close the program
            pids = program_pids(self.program)
            if self._stop.is_set():
                break
            if not pids:
                self.program_alive = False
                self.state, self.note = "closed", f"{name} was closed outside the hub - Start opens it again"
                self.log(f"ffb: {self.note}")
                return
        if log_path:
            self._forward(pos, log_path)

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
            if self._restart:
                self._restart = False
                self.log(f"ffb: starting {cfg['script']} again")
                continue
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
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=child_env(cfg))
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
            pos = self._forward(pos, self.log_path)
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

    def _forward(self, pos, path):
        """Pass a log file's new lines on to the app's log."""
        if not path:
            return pos
        try:
            with open(path, "rb") as f:                       # bytes: positions stay exact with CRLF line ends
                if os.fstat(f.fileno()).st_size < pos:        # started afresh (rotated / cleared): from the start
                    pos = 0
                f.seek(pos)
                chunk = f.read()
        except OSError:
            return pos
        chunk = chunk[:chunk.rfind(b"\n") + 1]                # keep a half-written line for next time
        for line in chunk.decode("utf-8", errors="replace").splitlines():
            if line.strip() and SDK_DEBUG not in line:        # MOZA SDK chatter: kept in the script's own log
                self.log(f"ffb: {line}")
        return pos + len(chunk)
