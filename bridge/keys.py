"""Keyboard side of the bridge: which key each game action is on, and pressing it into Star Citizen.

- DEFAULTS: SC's default keyboard binds for the actions the MFD pages use (LIVE 4.10.201.48085).
  "-" = no default keyboard bind.
- Your own rebinds are read from actionmaps.xml and override the defaults.
- press() only sends keys while StarCitizen.exe is the window in front.
"""
import os
import sys
import time
import xml.etree.ElementTree as ET

# action: (default key, mode)   mode "tap" or "hold"
DEFAULTS = {
    "v_power_toggle": ("u", "tap"),
    "v_power_toggle_thrusters": ("i", "tap"),
    "v_power_toggle_shields": ("o", "tap"),
    "v_power_toggle_weapons": ("p", "tap"),
    "v_engineering_assignment_engine_increase": ("f6", "tap"),
    "v_engineering_assignment_engine_decrease": ("f6+lalt", "tap"),
    "v_engineering_assignment_engine_max": ("f6", "hold"),
    "v_engineering_assignment_shields_increase": ("f7", "tap"),
    "v_engineering_assignment_shields_decrease": ("f7+lalt", "tap"),
    "v_engineering_assignment_shields_max": ("f7", "hold"),
    "v_engineering_assignment_weapons_increase": ("f5", "tap"),
    "v_engineering_assignment_weapons_decrease": ("f5+lalt", "tap"),
    "v_engineering_assignment_weapons_max": ("f5", "hold"),
    "v_engineering_assignment_reset": ("f8", "tap"),
    "v_weapon_countermeasure_decoy_launch": ("h", "hold"),
    "v_weapon_countermeasure_noise_launch": ("j", "tap"),
    "v_weapon_gimbals_state_toggle": ("g", "tap"),
    "v_ifcs_vector_decoupling_toggle": ("c", "tap"),
    "v_ifcs_gravity_compensation_toggle": ("-", "tap"),
    "v_ifcs_speed_limiter_toggle": ("-", "tap"),
    "v_flightready": ("ralt+r", "tap"),
    "v_lights": ("l", "tap"),
    "v_ifcs_proximity_assist_toggle": ("-", "tap"),
    "v_vtol_toggle": ("k", "tap"),
    "v_toggle_landing_system": ("n", "tap"),
    "v_ifcs_toggle_esp": ("-", "tap"),
    "v_ifcs_gsafe_on": ("-", "tap"),
    "v_ifcs_gsafe_off": ("-", "tap"),
    "v_ifcs_throttle_swap_mode": ("lalt+c", "tap"),
    "v_ifcs_stability_toggle": ("-", "tap"),
    "v_ifcs_wind_compensation_toggle": ("-", "tap"),
}
TAP_MS, HOLD_MS = 50, 700

# SC key name -> (scancode, extended)
SC = {**{c: (v, False) for c, v in zip("1234567890", range(0x02, 0x0C))},
      "minus": (0x0C, False), "equals": (0x0D, False), "backspace": (0x0E, False), "tab": (0x0F, False),
      **{c: (v, False) for c, v in zip("qwertyuiop", range(0x10, 0x1A))},
      "lbracket": (0x1A, False), "rbracket": (0x1B, False), "enter": (0x1C, False), "lctrl": (0x1D, False),
      **{c: (v, False) for c, v in zip("asdfghjkl", range(0x1E, 0x27))},
      "semicolon": (0x27, False), "apostrophe": (0x28, False), "grave": (0x29, False), "lshift": (0x2A, False),
      "backslash": (0x2B, False), **{c: (v, False) for c, v in zip("zxcvbnm", range(0x2C, 0x33))},
      "comma": (0x33, False), "period": (0x34, False), "slash": (0x35, False), "rshift": (0x36, False),
      "np_multiply": (0x37, False), "lalt": (0x38, False), "space": (0x39, False), "capslock": (0x3A, False),
      **{f"f{i}": (0x3A + i, False) for i in range(1, 11)}, "f11": (0x57, False), "f12": (0x58, False),
      "numlock": (0x45, False), "scrolllock": (0x46, False),
      "np_7": (0x47, False), "np_8": (0x48, False), "np_9": (0x49, False), "np_subtract": (0x4A, False),
      "np_4": (0x4B, False), "np_5": (0x4C, False), "np_6": (0x4D, False), "np_add": (0x4E, False),
      "np_1": (0x4F, False), "np_2": (0x50, False), "np_3": (0x51, False), "np_0": (0x52, False), "np_period": (0x53, False),
      "rctrl": (0x1D, True), "ralt": (0x38, True), "np_enter": (0x1C, True), "np_divide": (0x35, True),
      "home": (0x47, True), "up": (0x48, True), "pgup": (0x49, True), "left": (0x4B, True), "right": (0x4D, True),
      "end": (0x4F, True), "down": (0x50, True), "pgdn": (0x51, True), "insert": (0x52, True), "delete": (0x53, True)}
MODIFIERS = {"lalt", "ralt", "lctrl", "rctrl", "lshift", "rshift"}


def parse_combo(combo):
    """'f6+lalt' -> (['lalt'], 'f6'). Returns None if unbound or a key we don't know."""
    combo = "".join((combo or "").split()).lower()      # spaces anywhere are ignored: "lalt + n" = "lalt+n"
    if not combo or combo == "-":
        return None
    parts = combo.split("+")
    mods = [p for p in parts if p in MODIFIERS]
    keys = [p for p in parts if p not in MODIFIERS]
    if len(keys) != 1 and not (len(keys) == 0 and len(mods) == 1):
        return None
    key = keys[0] if keys else mods.pop()
    if key not in SC or any(m not in SC for m in mods):
        return None
    return mods, key


SC_DIR_DEFAULT = r"C:\Program Files\Roberts Space Industries\StarCitizen"


def default_actionmaps(channel, sc_dir=None):
    return os.path.join(sc_dir or SC_DIR_DEFAULT, channel,
                        r"user\client\0\Profiles\default\actionmaps.xml")


def load_binds(actionmaps_path, log):
    """DEFAULTS, overridden by the user's keyboard rebinds in actionmaps.xml."""
    binds = {a: {"combo": k, "mode": m, "source": "default"} for a, (k, m) in DEFAULTS.items()}
    if actionmaps_path and os.path.exists(actionmaps_path):
        try:
            root = ET.parse(actionmaps_path).getroot()
            n = 0
            for action in root.iter("action"):
                name = action.get("name")
                if name not in binds:
                    continue
                for rb in action.iter("rebind"):
                    inp = rb.get("input", "")
                    if inp.startswith("kb"):                 # kb1_lalt+c ; "kb1_ " means cleared
                        combo = inp.split("_", 1)[1] if "_" in inp else ""
                        binds[name].update(combo=combo.strip() or "-", source="yours")
                        n += 1
            log(f"read {n} keyboard rebind(s) from {actionmaps_path}")
        except Exception as e:
            log(f"could not read {actionmaps_path}: {e} (using defaults only)")
    else:
        log(f"no actionmaps.xml at {actionmaps_path} (using SC defaults only)")
        log("  fine if you never changed a keyboard bind; if SC lives elsewhere, set the Star Citizen folder in the app's Settings (or SC_DIR in start-bridge.bat)")
    return binds


def bind_report(binds, log):
    log("keyboard binds the bridge knows (SC defaults, overridden by your rebinds):")
    for a in sorted(binds):
        b = binds[a]
        ok = parse_combo(b["combo"])
        state = (b["combo"].upper() + (" (hold)" if b["mode"] == "hold" else "")) if ok else "UNBOUND - give it a key in SC"
        log(f"  {a:44} {state:28} {b['source']}")


# ---------------- Windows: foreground check + SendInput ----------------
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8

    def _key(name, up):
        code, ext = SC[name]
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if ext else 0)
        inp = INPUT(type=1)
        inp.u.ki = KEYBDINPUT(0, code, flags, 0, 0)
        if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
            raise OSError(ctypes.get_last_error())

    def sc_in_front():
        hwnd = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return False
            return os.path.basename(buf.value).lower() == "starcitizen.exe"
        finally:
            kernel32.CloseHandle(h)
else:                                      # lets the bridge run (dry) off Windows for testing
    def _key(name, up):
        raise OSError("keypresses only work on Windows")

    def sc_in_front():
        return False


def press(bind):
    """Blocking. Returns (ok, why). Run it in a thread."""
    parsed = parse_combo(bind["combo"])
    if not parsed:
        return False, "unbound"
    if not sc_in_front():
        return False, "SC not in front"
    mods, key = parsed
    hold = (bind.get("ms") or (HOLD_MS if bind["mode"] == "hold" else TAP_MS)) / 1000
    down = []
    try:
        for m in mods:
            _key(m, False); down.append(m)
            time.sleep(0.015)
        _key(key, False); down.append(key)
        time.sleep(hold)
    finally:
        for k in reversed(down):          # always release whatever went down
            try:
                _key(k, True)
            except OSError:
                pass
            time.sleep(0.01)
    return True, "sent " + bind["combo"].upper() + (f" ({int(hold * 1000)} ms)" if hold * 1000 > TAP_MS else "")


def custom_bind(spec):
    """'key:lalt+n' or 'key:lalt+n@700' (press length in ms) -> a bind for press(), or None if the keys are wrong."""
    body = spec[4:].strip().lower()
    ms = None
    if "@" in body:
        body, _, length = body.partition("@")
        try:
            ms = max(20, min(5000, int(length)))
        except ValueError:
            return None
    if not parse_combo(body):
        return None
    return {"combo": body, "mode": "hold" if ms and ms > TAP_MS else "tap", "ms": ms, "source": "custom"}


KEY_NAMES = sorted(SC)
