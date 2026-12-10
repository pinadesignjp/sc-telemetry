"""The cockpit panel for the app: which displays there are, and opening / closing the panel on one of them.

The panel is the MFD page the bridge serves (http://127.0.0.1:<port>/mfd/), opened in a Chrome / Edge window
of its own: a separate browser profile (so its flags apply even with your normal Chrome open), kiosk
fullscreen on the chosen display, timers kept running while the game has focus (Cougar polling), sound
allowed without a click. Same flags the start-cockpit.ps1 launcher used.

Chrome hands a new window to an already running instance of the same profile and the started process exits at
once, so the panel is followed by its profile name in the process command line (as the launcher scripts did),
not by the process the app started.

Displays are remembered by Windows' device name (\\\\.\\DISPLAY3). That name can change when a cable moves to
another port or after some driver updates; if the saved one is gone, find_display() falls back to a display of
the saved size and says so, and to nothing rather than a wrong guess.
"""
import os
import subprocess
import sys

IS_WINDOWS = sys.platform == "win32"
PROFILE_NAME = "sc-mfd-browser"          # same profile folder as the launcher: the panel keeps its settings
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


def find_browser():
    for path in BROWSERS:
        if path and os.path.isfile(path):
            return path
    return None


def panel_url(port, cougars=True):
    return f"http://127.0.0.1:{port}/mfd/" + ("?cougars=1" if cougars else "")


def profile_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), PROFILE_NAME)


def panel_pids():
    """Main browser processes running the panel profile (Windows; helpers with --type= are left out)."""
    if not IS_WINDOWS:
        return []
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'chrome.exe','msedge.exe' -and "
          f"$_.CommandLine -like '*{PROFILE_NAME}*' -and $_.CommandLine -notlike '*--type=*' }} | "
          "ForEach-Object { $_.ProcessId }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    return [int(x) for x in r.stdout.split() if x.strip().isdigit()]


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


def browser_args(browser, url, display):
    return [browser, f"--user-data-dir={profile_dir()}", f"--app={url}",
            f"--window-position={display['x']},{display['y']}", f"--window-size={display['w']},{display['h']}",
            "--kiosk", "--no-first-run", "--no-default-browser-check",
            "--disable-background-timer-throttling",          # keep polling the Cougars while SC has focus
            "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
            "--autoplay-policy=no-user-gesture-required"]


class Panel:
    """One kiosk panel window that this app opened."""

    def __init__(self, log=print):
        self.log = log
        self.pid = None                   # the browser process that shows the panel (not always the one started)

    @property
    def open(self):
        return pid_alive(self.pid)

    def show(self, url, display):
        """Open the panel. Returns an error text, or None."""
        if self.open:
            return None
        browser = find_browser()
        if not browser:
            return "Chrome / Edge not found"
        try:
            proc = subprocess.Popen(browser_args(browser, url, display))
        except OSError as e:
            return f"couldn't start the browser: {e}"
        try:                                                 # still running after 3 s = it's the panel itself
            proc.wait(3)
        except subprocess.TimeoutExpired:
            self.pid = proc.pid
        else:                                                # handed over to a running instance: find that one
            pids = panel_pids()
            self.pid = pids[0] if pids else None
            if not self.pid:
                return "the browser closed again straight away"
        self.log(f"cockpit panel opened on display {describe(display)} ({url})")
        return None

    def close(self):
        """Close the panel: our process and any other browser running the panel profile (as stop-cockpit did)."""
        pids = {p for p in [self.pid] + panel_pids() if pid_alive(p)}
        for pid in pids:
            if IS_WINDOWS:                                   # the browser's helper processes go with it
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                try:
                    os.kill(pid, 15)
                except OSError:
                    pass
        self.pid = None
        if pids:
            self.log("cockpit panel closed")
