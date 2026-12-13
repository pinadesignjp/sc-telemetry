"""The cockpit windows for the app: which displays there are, and opening / closing a panel window on one of them.

A cockpit window is the MFD page the bridge serves (http://127.0.0.1:<port>/mfd/?window=<id>), opened in a Chrome /
Edge window of its own: kiosk fullscreen on its display, timers kept running while the game has focus (MFD button
polling), sound allowed without a click. Which screens a window shows is in the cockpit layout (bridge.py,
cockpit-layout.json); the page asks the bridge for them.

Every window has its own browser profile folder, %LOCALAPPDATA%\\SC Telemetry\\browser\\<window> (Local, not Roaming:
browser caches shouldn't travel with a roaming Windows profile). Chrome hands a new window to an already running
instance of the same profile (and then ignores --kiosk / the position for it), so two windows can't share one.
Folders from before (%LOCALAPPDATA%\\sc-mfd-browser for "cockpit", sc-mfd-<window> for others) are moved there by
migrate_profiles(), so a window keeps its saved page settings.

A window is followed by its profile folder in the browser's command line, matched exactly (sc-mfd-browser must not
match sc-mfd-browser-2), not by the process the app started: that one exits at once when Chrome hands over.

Displays are remembered by Windows' device name (\\\\.\\DISPLAY3). That name can change when a cable moves to
another port or after some driver updates; if the saved one is gone, find_display() falls back to a display of
the saved size and says so, and to nothing rather than a wrong guess.
"""
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

IS_WINDOWS = sys.platform == "win32"
LEGACY_PROFILE = "sc-mfd-browser"        # the first panel's profile folder (window "cockpit"), before migrate_profiles()
PROFILE_PREFIX = "sc-mfd-"               # other windows' folders before migrate_profiles()
APP_FOLDER = "SC Telemetry"              # same name as the app's data folder
WINDOW_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,23}$")
BROWSERS = [
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Google\Chrome\Application\chrome.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Google\Chrome\Application\chrome.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Microsoft\Edge\Application\msedge.exe"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Microsoft\Edge\Application\msedge.exe"),
]


def list_displays():
    """Displays as Windows numbers them: [{"id", "x", "y", "w", "h", "primary", "n"}], in Windows' order.

    Coordinates are those of this process (the app is DPI-aware). Empty list where it can't be asked."""
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                              wintypes.LPARAM)

    def cb(hmon, _hdc, _rect, _data):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            found.append({"id": mi.szDevice, "x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                          "primary": bool(mi.dwFlags & 1)})
        return 1

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    for d in found:                                         # \\.\DISPLAY3 -> 3, as in Windows' display settings
        digits = "".join(c for c in d["id"] if c.isdigit())
        d["n"] = int(digits) if digits else 0
    return sorted(found, key=lambda d: d["n"])


def describe(d):
    return f"{d['n']}: {d['w']}×{d['h']} at {d['x']},{d['y']}" + ("  (main)" if d["primary"] else "")


def display_ref(d):
    """What the layout file keeps of a display: its device name, and its size as a fallback."""
    return {"device": d["id"], "w": d["w"], "h": d["h"]}


def find_display(displays, saved_id, saved_size=None):
    """The saved display, or one of the saved size, or None. Returns (display, note)."""
    for d in displays:
        if d["id"] == saved_id:
            return d, None
    if saved_size:
        same = [d for d in displays if (d["w"], d["h"]) == tuple(saved_size)]
        if len(same) == 1:
            return same[0], f"saved display {saved_id} not found - using the {saved_size[0]}×{saved_size[1]} one"
        if same:
            return None, f"saved display {saved_id} not found and several are {saved_size[0]}×{saved_size[1]} - pick one in Setup"
    return None, (f"saved display {saved_id} not found - pick one in Setup" if saved_id else "no display chosen - see Setup")


def window_display(displays, win):
    """find_display() for a layout window's "display" entry."""
    ref = win.get("display") if isinstance(win.get("display"), dict) else {}
    size = [ref["w"], ref["h"]] if isinstance(ref.get("w"), int) and isinstance(ref.get("h"), int) else None
    return find_display(displays, ref.get("device") or "", size)


def find_browser():
    for path in BROWSERS:
        if path and os.path.isfile(path):
            return path
    return None


def window_url(port, window_id, adjust=False):
    """The page for one cockpit window. The app's windows always read their claimed MFD units (cougars=1);
    a page opened by hand (a test tab, a tablet) doesn't unless asked."""
    return (f"http://127.0.0.1:{port}/mfd/?window={quote(window_id)}&cougars=1" + ("&adjust=1" if adjust else ""))


def _local():
    return os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")


def browser_root():
    """Where the cockpit windows' browser profiles live (the Setup's Browser folder button opens it)."""
    return os.path.join(_local(), APP_FOLDER, "browser")


def legacy_dir(window_id):
    return os.path.join(_local(), LEGACY_PROFILE if window_id == "cockpit" else PROFILE_PREFIX + window_id)


def profile_dir(window_id):
    """The window's profile folder. An old folder that couldn't be moved yet (its browser was still running) is
    used where it is, so the window keeps its settings; migrate_profiles() moves it on a later start."""
    new, old = os.path.join(browser_root(), window_id), legacy_dir(window_id)
    return old if not os.path.isdir(new) and os.path.isdir(old) else new


def migrate_profiles(window_ids, log=print):
    """Move old profile folders into browser_root(). Call before any window opens. A folder a running browser
    still holds can't be moved: it stays in use where it is and is tried again next time."""
    for wid in window_ids:
        new, old = os.path.join(browser_root(), wid), legacy_dir(wid)
        if os.path.isdir(new) or not os.path.isdir(old):
            continue
        try:
            os.makedirs(browser_root(), exist_ok=True)
            os.replace(old, new)
            log(f"cockpit window {wid}: browser profile moved to {new}")
        except OSError as e:
            log(f"cockpit window {wid}: couldn't move the browser profile from {old} yet ({e.strerror or e}) - "
                "using it where it is; close that window's browser and restart the app to move it")


def uses_profile(cmdline, folder):
    """Is this browser command line running exactly this profile folder? (Quoted or not; case-insensitive,
    as Windows paths are.) sc-mfd-browser must not match sc-mfd-browser-2."""
    pat = r'--user-data-dir="?' + re.escape(folder) + r'"?(?=\s|$)'
    return re.search(pat, cmdline or "", re.IGNORECASE) is not None


def browser_processes():
    """[(pid, command line)] of the main Chrome / Edge processes of any cockpit window, old folder names included
    (helpers with --type= left out)."""
    if not IS_WINDOWS:
        return []
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'chrome.exe','msedge.exe' -and "
          f"($_.CommandLine -like '*{PROFILE_PREFIX}*' -or $_.CommandLine -like '*{APP_FOLDER}\\browser*') -and "
          "$_.CommandLine -notlike '*--type=*' } | "
          "ForEach-Object { [pscustomobject]@{ pid = $_.ProcessId; cmd = $_.CommandLine } } | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(r.stdout) if r.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(data, dict):                     # one process: PowerShell gives an object, not a list
        data = [data]
    return [(int(x["pid"]), x.get("cmd") or "") for x in data if isinstance(x, dict) and str(x.get("pid", "")).isdigit()]


def profile_pids(folder, procs=None):
    return [pid for pid, cmd in (browser_processes() if procs is None else procs) if uses_profile(cmd, folder)]


def pid_alive(pid):
    if not pid:
        return False
    if not IS_WINDOWS:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)                  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    try:
        return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def browser_args(browser, url, display, folder):
    return [browser, f"--user-data-dir={folder}", f"--app={url}",
            f"--window-position={display['x']},{display['y']}", f"--window-size={display['w']},{display['h']}",
            "--kiosk", "--no-first-run", "--no-default-browser-check",
            "--disable-background-timer-throttling",          # keep polling the MFD buttons while SC has focus
            "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
            "--autoplay-policy=no-user-gesture-required"]


def kill(pids):
    for pid in pids:
        if IS_WINDOWS:                                       # the browser's helper processes go with it
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            try:
                os.kill(pid, 15)
            except OSError:
                pass


class Panel:
    """One cockpit window that this app opened (one browser profile)."""

    def __init__(self, window_id, log=print):
        self.id = window_id
        self.folder = profile_dir(window_id)
        self.log = log
        self.pid = None                   # the browser process that shows the window (not always the one started)

    @property
    def open(self):
        return pid_alive(self.pid)

    def show(self, url, display):
        """Open the window. Returns an error text, or None."""
        if self.open:
            return None
        browser = find_browser()
        if not browser:
            return "Chrome / Edge not found"
        try:
            proc = subprocess.Popen(browser_args(browser, url, display, self.folder))
        except OSError as e:
            return f"couldn't start the browser: {e}"
        try:                                                 # still running after 3 s = it's the window itself
            proc.wait(3)
        except subprocess.TimeoutExpired:
            self.pid = proc.pid
        else:                                                # handed over to a running instance: find that one
            pids = profile_pids(self.folder)
            self.pid = pids[0] if pids else None
            if not self.pid:
                return "the browser closed again straight away"
        self.log(f"cockpit window {self.id} opened on display {describe(display)}")
        return None

    def close(self, procs=None):
        """Close this window: our process and any other browser running exactly this profile."""
        pids = {p for p in [self.pid] + profile_pids(self.folder, procs) if pid_alive(p)}
        kill(pids)
        self.pid = None
        if pids:
            self.log(f"cockpit window {self.id} closed")
