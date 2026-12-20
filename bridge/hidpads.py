"""Direct MFD button reading: the bridge reads game controllers itself, for units the browser can't read in full.

Chrome and Edge give a page at most 32 buttons per game controller (Chromium's Gamepad::kButtonsLengthCap).
Units with more lose the rest: WinWing MFDs report 50 buttons and OSB 1 is button 42, so most OSBs never reach
the page. With --direct-buttons the bridge reads every joystick / gamepad HID device through Windows' hid.dll
(the same calls Chromium makes, without the cap) and sends the button states to the pages. A page then uses these
in place of the browser's copy of the same unit (same vendor / product id).

- Nothing to install: hid.dll, setupapi.dll and kernel32.dll come with Windows; ctypes comes with Python.
- Read-only and shared: devices are opened for reading with full sharing, so the game, the vendor's own software
  and the browser keep reading them as before. Nothing is ever written to a device.
- Button numbers match the browser's: index = HID button usage - 1. Units linked and taught in the browser keep
  their mapping.
- Ids match the browser's too: "<product name> (Vendor: 044f Product: b351)", so linked units are found either way.
- Units plugged in later are found within SCAN_S; a unit that goes away is dropped.
- Index (the pad slot the pages see) = 100 + n, so it never clashes with the browser's slots 0-3. It stays the
  same for a device path while the bridge runs.

On other systems available() is False and start() only says so.
"""
import ctypes
import sys
import threading
import time
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

SCAN_S = 2.0                     # how often to look for units plugged in since
INDEX_BASE = 100                 # pad slots for direct units (the browser uses 0-3)
JOY_USAGES = {(0x01, 0x04), (0x01, 0x05)}   # Generic Desktop page: joystick, gamepad
BUTTON_PAGE = 0x09

GENERIC_READ = 0x80000000
FILE_SHARE_READ, FILE_SHARE_WRITE = 0x1, 0x2
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
DIGCF_PRESENT, DIGCF_DEVICEINTERFACE = 0x2, 0x10
ERROR_IO_PENDING = 997
WAIT_OBJECT_0 = 0
HIDP_INPUT = 0
HIDP_STATUS_SUCCESS = 0x00110000
# fixed widths (Windows sizes on every system, so the structs can be checked anywhere)
DWORD = ULONG = ctypes.c_uint32
LONG = ctypes.c_int32
USHORT = WORD = ctypes.c_uint16


class GUID(ctypes.Structure):
    _fields_ = [("Data1", DWORD), ("Data2", WORD), ("Data3", WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", DWORD), ("InterfaceClassGuid", GUID), ("Flags", DWORD),
                ("Reserved", ctypes.c_size_t)]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", ULONG), ("VendorID", USHORT), ("ProductID", USHORT),
                ("VersionNumber", USHORT)]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", USHORT), ("UsagePage", USHORT),
                ("InputReportByteLength", USHORT), ("OutputReportByteLength", USHORT),
                ("FeatureReportByteLength", USHORT), ("Reserved", USHORT * 17),
                ("NumberLinkCollectionNodes", USHORT),
                ("NumberInputButtonCaps", USHORT), ("NumberInputValueCaps", USHORT),
                ("NumberInputDataIndices", USHORT),
                ("NumberOutputButtonCaps", USHORT), ("NumberOutputValueCaps", USHORT),
                ("NumberOutputDataIndices", USHORT),
                ("NumberFeatureButtonCaps", USHORT), ("NumberFeatureValueCaps", USHORT),
                ("NumberFeatureDataIndices", USHORT)]


class HIDP_BUTTON_CAPS(ctypes.Structure):
    # the union at the end is read as its Range form; for a single button (IsRange false) UsageMin is the usage
    _fields_ = [("UsagePage", USHORT), ("ReportID", ctypes.c_ubyte), ("IsAlias", ctypes.c_ubyte),
                ("BitField", USHORT), ("LinkCollection", USHORT),
                ("LinkUsage", USHORT), ("LinkUsagePage", USHORT),
                ("IsRange", ctypes.c_ubyte), ("IsStringRange", ctypes.c_ubyte),
                ("IsDesignatorRange", ctypes.c_ubyte), ("IsAbsolute", ctypes.c_ubyte),
                ("ReportCount", USHORT), ("Reserved2", USHORT), ("Reserved", ULONG * 9),
                ("UsageMin", USHORT), ("UsageMax", USHORT),
                ("StringMin", USHORT), ("StringMax", USHORT),
                ("DesignatorMin", USHORT), ("DesignatorMax", USHORT),
                ("DataIndexMin", USHORT), ("DataIndexMax", USHORT)]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", DWORD), ("OffsetHigh", DWORD), ("hEvent", wintypes.HANDLE)]


_api = None


def _bind():
    """The DLL functions, with their argument and return types (handles are 64-bit: never leave them as int)."""
    global _api
    if _api is not None:
        return _api
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    hid = ctypes.WinDLL("hid", use_last_error=True)
    sapi = ctypes.WinDLL("setupapi", use_last_error=True)
    H, B, P, U = wintypes.HANDLE, wintypes.BOOL, ctypes.c_void_p, ULONG

    def fn(dll, name, res, *args):
        f = getattr(dll, name)
        f.restype, f.argtypes = res, list(args)
        return f
    a = {
        "HidD_GetHidGuid": fn(hid, "HidD_GetHidGuid", None, ctypes.POINTER(GUID)),
        "HidD_GetAttributes": fn(hid, "HidD_GetAttributes", wintypes.BOOLEAN, H, ctypes.POINTER(HIDD_ATTRIBUTES)),
        "HidD_GetProductString": fn(hid, "HidD_GetProductString", wintypes.BOOLEAN, H, P, U),
        "HidD_GetPreparsedData": fn(hid, "HidD_GetPreparsedData", wintypes.BOOLEAN, H, ctypes.POINTER(P)),
        "HidD_FreePreparsedData": fn(hid, "HidD_FreePreparsedData", wintypes.BOOLEAN, P),
        "HidP_GetCaps": fn(hid, "HidP_GetCaps", LONG, P, ctypes.POINTER(HIDP_CAPS)),
        "HidP_GetButtonCaps": fn(hid, "HidP_GetButtonCaps", LONG, ctypes.c_int,
                                 ctypes.POINTER(HIDP_BUTTON_CAPS), ctypes.POINTER(USHORT), P),
        "HidP_MaxUsageListLength": fn(hid, "HidP_MaxUsageListLength", U, ctypes.c_int, USHORT, P),
        "HidP_GetUsages": fn(hid, "HidP_GetUsages", LONG, ctypes.c_int, USHORT, USHORT,
                             ctypes.POINTER(USHORT), ctypes.POINTER(U), P, P, U),
        "SetupDiGetClassDevsW": fn(sapi, "SetupDiGetClassDevsW", H, ctypes.POINTER(GUID), wintypes.LPCWSTR,
                                   wintypes.HWND, DWORD),
        "SetupDiEnumDeviceInterfaces": fn(sapi, "SetupDiEnumDeviceInterfaces", B, H, P, ctypes.POINTER(GUID),
                                          DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)),
        "SetupDiGetDeviceInterfaceDetailW": fn(sapi, "SetupDiGetDeviceInterfaceDetailW", B, H,
                                               ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), P, DWORD,
                                               ctypes.POINTER(DWORD), P),
        "SetupDiDestroyDeviceInfoList": fn(sapi, "SetupDiDestroyDeviceInfoList", B, H),
        "CreateFileW": fn(k32, "CreateFileW", H, wintypes.LPCWSTR, DWORD, DWORD, P,
                          DWORD, DWORD, H),
        "CloseHandle": fn(k32, "CloseHandle", B, H),
        "CreateEventW": fn(k32, "CreateEventW", H, P, B, B, wintypes.LPCWSTR),
        "ResetEvent": fn(k32, "ResetEvent", B, H),
        "ReadFile": fn(k32, "ReadFile", B, H, P, DWORD, ctypes.POINTER(DWORD),
                       ctypes.POINTER(OVERLAPPED)),
        "GetOverlappedResult": fn(k32, "GetOverlappedResult", B, H, ctypes.POINTER(OVERLAPPED),
                                  ctypes.POINTER(DWORD), B),
        "WaitForSingleObject": fn(k32, "WaitForSingleObject", DWORD, H, DWORD),
        "CancelIo": fn(k32, "CancelIo", B, H),
    }
    _api = a
    return a


def available():
    return IS_WINDOWS


def _ok(status):
    return (status & 0xFFFFFFFF) == HIDP_STATUS_SUCCESS


def _paths():
    """Device paths of every HID interface present."""
    a = _api
    guid = GUID()
    a["HidD_GetHidGuid"](ctypes.byref(guid))
    info = a["SetupDiGetClassDevsW"](ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if not info or info == INVALID_HANDLE_VALUE:
        return []
    out = []
    try:
        i = 0
        while True:
            d = SP_DEVICE_INTERFACE_DATA()
            d.cbSize = ctypes.sizeof(d)
            if not a["SetupDiEnumDeviceInterfaces"](info, None, ctypes.byref(guid), i, ctypes.byref(d)):
                break
            i += 1
            need = DWORD()
            a["SetupDiGetDeviceInterfaceDetailW"](info, ctypes.byref(d), None, 0, ctypes.byref(need), None)
            if need.value < 6:
                continue
            buf = ctypes.create_string_buffer(need.value + 2)
            # SP_DEVICE_INTERFACE_DETAIL_DATA_W.cbSize: the struct's own size (DWORD + one WCHAR, padded): 8 on
            # 64-bit Python, 6 on 32-bit
            ctypes.c_uint32.from_buffer(buf).value = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if a["SetupDiGetDeviceInterfaceDetailW"](info, ctypes.byref(d), buf, need.value, None, None):
                out.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
    finally:
        a["SetupDiDestroyDeviceInfoList"](info)
    return out


def _open(path, access, flags=0):
    h = _api["CreateFileW"](path, access, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, flags, None)
    return None if not h or h == INVALID_HANDLE_VALUE else h


def _describe(path):
    """(id, buttons, report length, preparsed data) for a joystick / gamepad with buttons, else None.
    The preparsed data stays with the caller (freed when its reader ends)."""
    a = _api
    h = _open(path, 0)                      # access 0: attributes and caps only (works while others hold it)
    if h is None:
        return None
    pre = ctypes.c_void_p()
    try:
        attr = HIDD_ATTRIBUTES()
        attr.Size = ctypes.sizeof(attr)
        if not a["HidD_GetAttributes"](h, ctypes.byref(attr)):
            return None
        if not a["HidD_GetPreparsedData"](h, ctypes.byref(pre)):
            return None
        caps = HIDP_CAPS()
        if not _ok(a["HidP_GetCaps"](pre, ctypes.byref(caps))) or (caps.UsagePage, caps.Usage) not in JOY_USAGES:
            a["HidD_FreePreparsedData"](pre)
            return None
        count = 0
        n = USHORT(caps.NumberInputButtonCaps)
        if n.value:
            bcaps = (HIDP_BUTTON_CAPS * n.value)()
            if _ok(a["HidP_GetButtonCaps"](HIDP_INPUT, bcaps, ctypes.byref(n), pre)):
                for c in bcaps[:n.value]:
                    if c.UsagePage == BUTTON_PAGE:
                        count = max(count, c.UsageMax if c.IsRange else c.UsageMin)
        if not count or not caps.InputReportByteLength:
            a["HidD_FreePreparsedData"](pre)
            return None
        name = ctypes.create_unicode_buffer(127)
        product = name.value.strip() if a["HidD_GetProductString"](h, name, ctypes.sizeof(name)) else ""
        pid = f"{product or 'HID device'} (Vendor: {attr.VendorID:04x} Product: {attr.ProductID:04x})"
        return pid, count, caps.InputReportByteLength, pre
    finally:
        a["CloseHandle"](h)


class _Unit:
    """One unit being read on its own thread."""

    def __init__(self, owner, path, index, pid, count, report_len, pre):
        self.owner, self.path, self.index, self.id, self.count = owner, path, index, pid, count
        self.report_len, self.pre = report_len, pre
        self.by_report = {}                 # report id -> set of pressed button indices (units may split buttons)
        self.alive = True
        self.thread = threading.Thread(target=self._run, name=f"hid-{index}", daemon=True)

    def down(self):
        out = set()
        for s in list(self.by_report.values()):
            out |= s
        return sorted(i for i in out if i < self.count)

    def _run(self):
        a = _api
        h = _open(self.path, GENERIC_READ, FILE_FLAG_OVERLAPPED)
        if h is None:
            self.owner._gone(self, "couldn't open it for reading")
            a["HidD_FreePreparsedData"](self.pre)
            return
        ev = a["CreateEventW"](None, True, False, None)
        ov = OVERLAPPED()
        ov.hEvent = ev
        buf = ctypes.create_string_buffer(self.report_len)
        maxu = max(1, a["HidP_MaxUsageListLength"](HIDP_INPUT, BUTTON_PAGE, self.pre))
        usages = (USHORT * maxu)()
        got = DWORD()
        why = None
        try:
            while not self.owner._stop.is_set():
                a["ResetEvent"](ev)
                if not a["ReadFile"](h, buf, self.report_len, None, ctypes.byref(ov)):
                    err = ctypes.get_last_error()
                    if err != ERROR_IO_PENDING:
                        why = f"read error {err}"
                        break
                while a["WaitForSingleObject"](ev, 250) != WAIT_OBJECT_0:
                    if self.owner._stop.is_set():
                        a["CancelIo"](h)
                        a["GetOverlappedResult"](h, ctypes.byref(ov), ctypes.byref(got), True)   # wait it out
                        return
                if not a["GetOverlappedResult"](h, ctypes.byref(ov), ctypes.byref(got), False):
                    why = f"read error {ctypes.get_last_error()}"
                    break
                if got.value:
                    self._report(buf, got.value, usages, maxu)
        finally:
            a["CloseHandle"](ev)
            a["CloseHandle"](h)
            a["HidD_FreePreparsedData"](self.pre)
            self.alive = False
            if why is not None or not self.owner._stop.is_set():
                self.owner._gone(self, why or "unplugged")

    def _report(self, buf, length, usages, maxu):
        n = ULONG(maxu)
        st = _api["HidP_GetUsages"](HIDP_INPUT, BUTTON_PAGE, 0, usages, ctypes.byref(n), self.pre, buf, length)
        if not _ok(st):                    # e.g. a report id without buttons: leave the state as it is
            return
        now = {u - 1 for u in usages[:n.value] if u > 0}
        rid = buf.raw[0]
        if self.by_report.get(rid) != now:
            self.by_report[rid] = now
            self.owner._changed()


class DirectPads:
    """Reads every joystick / gamepad unit. on_change() is called from the reader threads (keep it short and
    thread-safe); snapshot() gives what the pages get."""

    def __init__(self, log, on_change):
        self.log, self.on_change = log, on_change
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._units = {}                   # path -> _Unit
        self._slots = {}                   # path -> index, kept while the bridge runs
        self._failed = set()               # paths that aren't units we read (checked once per plug-in)
        self._thread = None

    def start(self):
        if not IS_WINDOWS:
            self.log("direct MFD buttons: only on Windows - the pages read buttons through the browser")
            return False
        try:
            _bind()
        except (OSError, AttributeError) as e:
            self.log(f"direct MFD buttons: Windows HID functions not available ({e}) - using the browser's")
            return False
        self._thread = threading.Thread(target=self._scan_loop, name="hid-scan", daemon=True)
        self._thread.start()
        self.log("direct MFD buttons: on (the bridge reads the units, not the browser)")
        return True

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(3)
        for u in list(self._units.values()):
            u.thread.join(1)
        self._units.clear()

    def snapshot(self):
        with self._lock:
            units = sorted(self._units.values(), key=lambda u: u.index)
        return [{"index": u.index, "id": u.id, "count": u.count, "down": u.down()} for u in units]

    def _changed(self):
        try:
            self.on_change()
        except Exception:
            pass

    def _gone(self, unit, why):
        with self._lock:
            if self._units.get(unit.path) is unit:
                del self._units[unit.path]
            if why.startswith("couldn't open"):  # not again every scan; checked again after a replug
                self._failed.add(unit.path)
        self.log(f"direct MFD buttons: {unit.id} gone ({why})")
        self._changed()

    def _scan_loop(self):
        while not self._stop.is_set():
            try:
                self._scan()
            except Exception as e:          # a scan that fails is tried again; the readers keep going
                self.log(f"direct MFD buttons: scan failed: {type(e).__name__}: {e}")
            self._stop.wait(SCAN_S)

    def _scan(self):
        present = set(_paths())
        self._failed &= present            # unplugged: check it again when it comes back
        for path in sorted(present):
            if self._stop.is_set():
                return
            with self._lock:
                if path in self._units or path in self._failed:
                    continue
            d = _describe(path)
            if d is None:
                self._failed.add(path)
                continue
            pid, count, report_len, pre = d
            index = self._slots.setdefault(path, INDEX_BASE + len(self._slots))
            unit = _Unit(self, path, index, pid, count, report_len, pre)
            with self._lock:
                self._units[path] = unit
            unit.thread.start()
            self.log(f"direct MFD buttons: {pid}, {count} buttons (slot {index})")
            self._changed()
