"""Cockpit timers: a manual stopwatch and an automatic flight timer.

The state lives in the hub, so the Stream Deck, the MFD pages and anything else show (and control) the same
timers, and reloading a page doesn't lose them. Like callouts.py: no I/O and no clock here, every call gets the
time in seconds (any monotonic clock, or a recording's t).

STOPWATCH   toggle() starts / stops it (it continues from where it stopped), reset() stops it and sets it to zero.
FLIGHT      starts by itself on take-off and stops on landing, from is_landed:
  - A take-off only counts after is_landed was seen true in this ship and then stays false for TAKEOFF_HOLD_S
    (is_landed also flickers when you sit down in a parked ship, or an elevator / pad nudges it). The time is
    counted from the moment it left the ground, not from when it was confirmed.
  - A landing only counts after LANDING_HOLD_S on the ground, so a bounce doesn't end the flight. The time stops
    at touchdown.
  - Leaving the seat in flight doesn't stop it. Turning up in another ship does (at the last moment the old one
    was seen), and so does a gap in the telemetry longer than GAP_MAX_S.
  - The hub started in mid-air: no take-off seen, so no flight time until the next one.
"""

TAKEOFF_HOLD_S = 3.0       # off the ground this long = a take-off
LANDING_HOLD_S = 3.0       # on the ground this long = a landing
GAP_MAX_S = 120.0          # no telemetry at all for longer than this: the flight is over


def fmt(seconds):
    """0:07, 12:34, 1:02:03"""
    s = int(max(0.0, seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Stopwatch:
    def __init__(self):
        self._kept = 0.0             # time from earlier runs
        self._since = None           # running since (None = stopped)

    @property
    def running(self):
        return self._since is not None

    def elapsed(self, now):
        return self._kept + (now - self._since if self.running else 0.0)

    def toggle(self, now):
        if self.running:
            self._kept, self._since = self.elapsed(now), None
        else:
            self._since = now

    def reset(self):
        self._kept, self._since = 0.0, None


class FlightTimer:
    def __init__(self):
        self._start = None           # take-off time of the current / last flight (None = none yet)
        self._end = None             # touchdown time (None while flying)
        self._ship = None            # the ship is_landed is being followed in
        self._was_landed = False     # seen on the ground in this ship
        self._flip = None            # when is_landed changed, until that's confirmed or taken back
        self._seen = 0.0             # last frame in this ship
        self._frame_t = None         # last frame of any kind

    @property
    def running(self):
        return self._start is not None and self._end is None

    def elapsed(self, now):
        """Seconds of the current or last flight, None if there wasn't one yet."""
        if self._start is None:
            return None
        if self._end is not None:
            return self._end - self._start
        return (now if self._flip is None else self._flip) - self._start     # touching down: hold the time

    def _end_at(self, t):
        self._end, self._flip, self._was_landed = t, None, False
        return "end"

    def update(self, frame, now):
        """Feed every frame. Returns "takeoff", "landing", "end" (over without a landing seen) or None."""
        event = None
        if self.running and self._frame_t is not None and now - self._frame_t > GAP_MAX_S:
            event = self._end_at(self._seen)
        self._frame_t = now

        state = ((frame or {}).get("vehicle") or {}).get("state")
        if not state:                                    # out of the seat: the ship may well fly on
            if not self.running:
                self._was_landed, self._flip = False, None
            return event
        ship = state.get("name") or state.get("class_name") or "?"
        if ship != self._ship:
            if self.running:
                event = self._end_at(self._seen)
            self._ship, self._was_landed, self._flip = ship, False, None
        self._seen = now

        landed = bool(((state.get("flight") or {}).get("state") or {}).get("is_landed"))
        if self.running:
            if not landed:
                self._flip = None                        # flying, or only a bounce
            elif self._flip is None:
                self._flip = now
            elif now - self._flip >= LANDING_HOLD_S:
                self._end, self._flip, self._was_landed = self._flip, None, True
                return "landing"
        elif landed:
            self._was_landed, self._flip = True, None
        elif self._was_landed:
            if self._flip is None:
                self._flip = now
            elif now - self._flip >= TAKEOFF_HOLD_S:
                self._start, self._end, self._flip = self._flip, None, None
                return "takeoff"
        return event


class Timers:
    """All of them, and what clients get to see."""

    # id -> name in the Stream Deck's Tap / Hold lists. Pages send {"press": id}, like a game action.
    ACTIONS = {"hub:stopwatch.toggle": "Stopwatch start / stop", "hub:stopwatch.reset": "Stopwatch reset (as Hold: 0.8 s)"}

    def __init__(self):
        self.stopwatch = Stopwatch()
        self.flight = FlightTimer()

    def action(self, action, now):
        """Run one of ACTIONS. Returns what happened (for the log), or None if it isn't one."""
        if action == "hub:stopwatch.toggle":
            self.stopwatch.toggle(now)
            return ("stopwatch started at " if self.stopwatch.running else "stopwatch stopped at ") \
                + fmt(self.stopwatch.elapsed(now))
        if action == "hub:stopwatch.reset":
            self.stopwatch.reset()
            return "stopwatch reset"
        return None

    def state(self, now):
        fl = self.flight.elapsed(now)
        return {"stopwatch": {"elapsed": round(self.stopwatch.elapsed(now), 1), "running": self.stopwatch.running},
                "flight": {"elapsed": None if fl is None else round(fl, 1), "running": self.flight.running}}
