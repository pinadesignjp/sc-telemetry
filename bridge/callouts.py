"""Landing callouts and warnings: which sound to play, and the warning words for the LAND page.

Ported unchanged from the MFD panel (mfd-live.html v3: trackCallouts()), so the voice comes from one place
(the bridge / app) instead of every open page. No I/O, no clock and no audio here: feed it frames, the
RadarTracker's output and a time; it returns what to say. Playing is audio.py's job.

Rules (tuned on recorded flights 2026-12-04 .. 12-09, see the constants):
  - Callouts (500 ... 10 m) only with the gear coming down / down, not landed, descending faster than
    CALLOUT_VS. Each plays once per downward crossing; it re-arms only after climbing back above
    CALLOUT_REARM(h) (over buildings the radar jumps up and down while you descend). After a radar dropout
    only the lowest height crossed plays; a height older than CALLOUT_STALE_S is forgotten.
  - SINK RATE: low, sinking fast, ground only seconds away. Repeats every SINK_REPEAT_S.
  - CHECK GEAR: gear up, low, slow and descending for CHKGEAR_HOLD_S. Repeats every CHKGEAR_REPEAT_S.
  - Heights are above the gear with the gear down, above the hull (radar minus the parked offset) with the
    gear up - i.e. RadarOut.height.

    calls = CalloutTracker(available={"500", "400", ..., "sink-rate", "check-gear"})
    out = calls.update(frame, radar_out, now)     # now in seconds
    out.play                                      # slot to play now ("500", "sink-rate", ...) or None
    out.sink_rate, out.check_gear                 # warning conditions right now (for the LAND page)
"""
from dataclasses import dataclass

CALLOUTS = [500, 400, 300, 200, 100, 50, 40, 30, 20, 10]   # one WAV per height, slot name = str(height)
CALLOUT_NEEDS_GEAR = True     # True: only with gear coming down / down
CALLOUT_VS = -0.5             # only while descending faster than this (m/s)
CALLOUT_STALE_S = 5.0         # last height older than this is forgotten (no "late" callouts from an old approach)
SINK_H = 100                  # SINK RATE below this height...
SINK_VS = -8                  # ...sinking faster than this (m/s)...
SINK_TTG_S = 4                # ...and ground less than this many seconds away at that rate
SINK_REPEAT_S = 3.0
CHKGEAR_H = 40                # CHECK GEAR: gear up below this height...
CHKGEAR_SPD = 15              # ...slower than this (m/s, so low fast passes don't count)...
CHKGEAR_VS = -1               # ...descending...
CHKGEAR_HOLD_S = 1.0          # ...for this long
CHKGEAR_REPEAT_S = 4.0

WARNINGS = ("sink-rate", "check-gear")
CALLOUTS_ON = "callouts-on"   # spoken when the callouts are switched back on (fallback: the lowest callout)
TIMER_DONE = "timer-done"     # a countdown reached zero (timers.py)
SLOTS = [str(h) for h in CALLOUTS] + list(WARNINGS) + [CALLOUTS_ON, TIMER_DONE]


def callout_rearm(h):
    """A callout plays again after climbing back above this (500 -> 630 m, 20 -> 30 m)."""
    return h * 1.25 + 5


def is_warning(slot):
    return slot in WARNINGS


def _num(v):
    try:
        return float(v) if v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


@dataclass
class CalloutOut:
    play: str | None           # slot to play now, or None
    sink_rate: bool            # SINK RATE condition right now
    check_gear: bool           # CHECK GEAR condition right now (held long enough)
    height: float | None       # the height the rules used (None = unknown this frame)


class CalloutTracker:
    def __init__(self, available=None):
        # Slots that have a sound. Heights without one are skipped entirely, like the panel did.
        self.available = set(SLOTS if available is None else available)
        self._done = set()            # heights already called on this approach
        self._last = None             # last height, and when
        self._last_t = 0.0
        self._cg_since = None         # CHECK GEAR condition true since (None = not)
        self._cg_last = -1e9          # last time CHECK GEAR played
        self._sr_last = -1e9          # last time SINK RATE played

    def _reset_approach(self):
        self._last = None
        self._done.clear()

    def update(self, frame, radar, now):
        vstate = ((frame or {}).get("vehicle") or {}).get("state")
        if not vstate:                                   # not in a vehicle
            self._reset_approach()
            return CalloutOut(None, False, False, None)
        if radar.radar is None:                          # space, stations, radar dropouts: keep the last good
            return CalloutOut(None, False, False, None)  # height, so afterwards only the lowest crossing plays
        if radar.landed:
            self._reset_approach()
            return CalloutOut(None, False, False, 0.0)

        inst = (vstate.get("flight") or {}).get("instruments") or {}
        vs, spd = _num(inst.get("vertical_speed_indicator")), _num(inst.get("speed"))
        gear_up = not radar.gear_down
        # The panel used radar minus the offset without clamping; RadarOut.height clamps at 0. Every rule below
        # compares the height with a positive threshold or with another height, so the result is the same.
        h = radar.height
        play = None

        # warnings
        low_slow = gear_up and h < CHKGEAR_H and spd < CHKGEAR_SPD and vs < CHKGEAR_VS
        if not low_slow:
            self._cg_since = None
        elif self._cg_since is None:
            self._cg_since = now
        check_gear = low_slow and now - self._cg_since >= CHKGEAR_HOLD_S
        sink = h > 2 and h < SINK_H and vs < SINK_VS and h / -vs < SINK_TTG_S
        if check_gear and now - self._cg_last >= CHKGEAR_REPEAT_S:
            self._cg_last = now
            play = "check-gear" if "check-gear" in self.available else None
        elif sink and now - self._sr_last >= SINK_REPEAT_S:
            self._sr_last = now
            play = "sink-rate" if "sink-rate" in self.available else None

        # re-arm only when actually climbing back up
        if vs > 1:
            for t in list(self._done):
                if h > callout_rearm(t):
                    self._done.discard(t)
        if gear_up and CALLOUT_NEEDS_GEAR:
            self._done.clear()
            self._last, self._last_t = h, now
            return CalloutOut(play, sink, check_gear, h)

        last = self._last if self._last is not None and now - self._last_t < CALLOUT_STALE_S else None
        if last is not None:
            crossed = [t for t in CALLOUTS if str(t) in self.available and last > t and h <= t and t not in self._done]
            self._done.update(crossed)
            if crossed and vs < CALLOUT_VS:
                call = str(min(crossed))
                # the panel played a warning and a callout in the same frame back to back; the callout
                # lost unless no warning was due (newest wins, but a callout never cuts a warning)
                play = play or call
        self._last, self._last_t = h, now
        return CalloutOut(play, sink, check_gear, h)
