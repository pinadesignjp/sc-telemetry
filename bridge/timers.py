"""Cockpit timers: three manual stopwatches and an automatic flight timer.

The state lives in the hub, so the Stream Deck, the MFD pages and anything else show (and control) the same
timers, and reloading a page doesn't lose them. Like callouts.py: no I/O and no clock here, every call gets the
time in seconds (any monotonic clock, or a recording's t).

STOPWATCHES toggle() starts / stops it (it continues from where it stopped), reset() stops it and sets it to zero.
            With a target (seconds) it's a countdown: clients show what's left, and due() reports zero once. It
            keeps counting after that, so you can see how far over you are.
FLIGHT      starts by itself on take-off and stops on landing, from is_landed:
  - A take-off only counts after TAKEOFF_HOLD_S off the ground (an elevator / pad can nudge is_landed). The time is
    counted from the moment it left the ground, not from when it was confirmed.
  - Sitting down in a ship that's already off the ground (a crew seat, a bike left floating, the hub started in
    mid-air): the flight counts from the first moment it moves at MOVING_MS. Not from is_landed alone: that can
    read false for ~10 s after sitting down in a parked ship.
  - A landing only counts after LANDING_HOLD_S on the ground, so a bounce doesn't end the flight, or when you leave
    the seat before that. The time stops at touchdown.
  - Out of the seat the time holds at the last moment it was certain: the game doesn't say whether the ship flies on
    (a walk through a big ship) or was left behind (stepping off a hovering bike). Back in the same ship, still in
    the air: it carries on, with the time away included. In another ship, or away for longer than AWAY_MAX_S: the
    flight ended when the seat was left. A gap in the telemetry counts as away.
"""

TAKEOFF_HOLD_S = 10.0      # off the ground this long = a take-off (an elevator nudge lasted 5 s, real hops 19 s and up)
MOVING_MS = 2.0            # m/s; take-off not seen: really flying above this (parked 0, an elevator nudge 0.7)
LANDING_HOLD_S = 3.0       # on the ground this long = a landing
COUNTDOWN_MIN = (1, 3, 5, 10, 15, 20, 30, 45, 60)      # what a deck key can count down from ("down5" = 5 minutes)
AWAY_MAX_S = 1800.0        # not in the seat for longer than this: the flight is over


def fmt(seconds):
    """0:07, 12:34, 1:02:03"""
    s = int(max(0.0, seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def style_target(style):
    """Seconds a key's style counts down from, 0 = counts up."""
    m = style[4:] if (style or "").startswith("down") else ""
    return int(m) * 60 if m.isdigit() else 0


class Stopwatch:
    def __init__(self):
        self.target = 0              # count down from this many seconds (0 = count up)
        self._called = False         # zero was already reported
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
        self._kept, self._since, self._called = 0.0, None, False

    def set_target(self, seconds, now):
        if seconds != self.target:
            self.target = seconds
            self._called = self.elapsed(now) >= seconds      # already past it: too late to call

    def due(self, now):
        """True once, when a countdown reaches zero."""
        if not self.target or not self.running or self._called or self.elapsed(now) < self.target:
            return False
        self._called = True
        return True


class FlightTimer:
    def __init__(self):
        self._start = None           # take-off time of the current / last flight (None = none yet)
        self._end = None             # touchdown time (None while flying)
        self._ship = None            # the ship is_landed is being followed in
        self._was_landed = False     # seen on the ground in this ship
        self._flip = None            # when is_landed changed, until that's confirmed or taken back
        self._seen = 0.0             # last frame in this ship
        self._seated = False

    @property
    def flying(self):
        """A flight has started and isn't over (you may be out of the seat)."""
        return self._start is not None and self._end is None

    @property
    def running(self):
        """The time is counting right now."""
        return self.flying and self._seated and self._flip is None

    def elapsed(self, now):
        """Seconds of the current or last flight, None if there wasn't one yet."""
        if self._start is None:
            return None
        if self._end is not None:
            return self._end - self._start
        if self._flip is not None:                       # touching down: hold the time
            return self._flip - self._start
        return (now if self._seated else self._seen) - self._start

    def _end_at(self, t):
        self._end, self._flip, self._was_landed = t, None, False
        return "end"

    def update(self, frame, now):
        """Feed every frame. Returns "takeoff", "landing", "end" (over without a landing seen) or None."""
        event = None
        if self.flying and now - self._seen > AWAY_MAX_S:
            event = self._end_at(self._seen)

        state = ((frame or {}).get("vehicle") or {}).get("state")
        self._seated = bool(state)
        if not state:
            if self.flying and self._flip is not None:   # touched down and got off right away
                self._end = self._flip
                event = "landing"
            self._flip = None
            if not self.flying:
                self._was_landed = False
            return event
        ship = state.get("name") or state.get("class_name") or "?"
        if ship != self._ship:
            if self.flying:
                event = self._end_at(self._seen)
            self._ship, self._was_landed, self._flip = ship, False, None
        self._seen = now

        fl = state.get("flight") or {}
        landed = bool((fl.get("state") or {}).get("is_landed"))
        if self.flying:
            if not landed:
                self._flip = None                        # flying, or only a bounce
            elif self._flip is None:
                self._flip = now
            elif now - self._flip >= LANDING_HOLD_S:
                self._end, self._flip, self._was_landed = self._flip, None, True
                return "landing"
        elif landed:
            self._was_landed, self._flip = True, None
        else:
            if self._flip is None:
                if self._was_landed or ((fl.get("instruments") or {}).get("speed") or 0.0) >= MOVING_MS:
                    self._flip = now
            elif now - self._flip >= TAKEOFF_HOLD_S:
                self._start, self._end, self._flip = self._flip, None, None
                return "takeoff"
        return event


class Timers:
    """All of them, and what clients get to see."""

    STOPWATCHES = ("stopwatch", "stopwatch2", "stopwatch3")
    # id -> name in the Stream Deck's Tap / Hold lists. On a key that shows a stopwatch they mean that one (deck.py).
    # Pages send {"press": id}, like a game action, with the stopwatch by name: "hub:stopwatch2.toggle". "@300" at
    # the end makes it count down from 300 s, "@0" count up; without it, it stays as it was.
    ACTIONS = {"hub:stopwatch.toggle": "Stopwatch start / stop", "hub:stopwatch.reset": "Stopwatch reset (as Hold: 0.8 s)"}

    def __init__(self):
        self.stopwatches = {name: Stopwatch() for name in self.STOPWATCHES}
        self.flight = FlightTimer()

    def action(self, action, now):
        """Run "hub:<stopwatch>.toggle" / ".reset" / ".target", with or without "@seconds". Returns what happened (for the log), or None if it isn't one."""
        name, _, verb = action.removeprefix("hub:").partition(".")
        verb, _, target = verb.partition("@")
        sw = self.stopwatches.get(name)
        if sw is None or (target and not (target.isdigit() and int(target) <= 86400)):
            return None
        if target:
            sw.set_target(int(target), now)
            if verb == "target":
                return f"{name} counts " + (f"down from {fmt(sw.target)}" if sw.target else "up")
        if verb == "toggle":
            sw.toggle(now)
            return f"{name} {'started' if sw.running else 'stopped'} at {fmt(sw.elapsed(now))}"
        if verb == "reset":
            sw.reset()
            return f"{name} reset"
        return None

    def due(self, now):
        """Names of the countdowns that just reached zero."""
        return [name for name, sw in self.stopwatches.items() if sw.due(now)]

    def state(self, now):
        fl = self.flight.elapsed(now)
        return {**{name: {"elapsed": round(sw.elapsed(now), 1), "running": sw.running,
                          "target": sw.target or None}
                   for name, sw in self.stopwatches.items()},
                "flight": {"elapsed": None if fl is None else round(fl, 1), "running": self.flight.running}}
