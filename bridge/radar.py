"""Radar altitude processing: one clean "height above the ground" from Star Citizen's radar_altitude.

Ported unchanged from the MFD panel (mfd-live.html v3: trackRadar(), the parked-offset learning in
trackCallouts() and the height rule shared by trackCallouts() / trackTerrain()), so every client can use
the same numbers instead of computing its own. No I/O and no clock of its own: feed it frames with a time.

What the game does (recordings 2026-12-04 .. 12-08, LIVE 4.10):
  - radar_altitude = 3.4e38 means "no reading" (space, stations).
  - Dropouts: low over high ground the radar suddenly JUMPS to the sea-level altitude and stays there
    5-19 s, then snaps back. Over the sea radar = altitude legitimately, but it gets there smoothly, so only
    a jump starts a dropout. During a dropout the filtered radar is None.
  - Gear coming down / down: radar measures from the gear (reads ~1-3 m at touchdown).
    Gear up: from the ship's reference point. Landed: jumps to the reference height (~14 m Connie, ~7 m
    Prowler) - learned per ship class as the "parked offset" and subtracted while the gear is up.
    Learned only while landed AND at rest (speed < 0.02 m/s for 1 s): the panel's version kept the last landed
    reading, which on lift-off is ~1 m too high (Connie 15.1 instead of 14.0).

    tracker = RadarTracker(offsets={})           # offsets: class_name -> parked radar (m); keep and reuse it
    out = tracker.update(frame, now)              # now in seconds (any monotonic clock, or a recording's t)
    out.height                                    # metres above the ground, or None
"""
from dataclasses import dataclass

NO_READING = 1e30          # radar / altitude above this = "no reading" (the game sends 3.4e38)
ECHO_MIN_M = 300           # dropout only possible above this sea-level altitude...
ECHO_TOL_M = 3             # ...with radar within this of the altitude...
ECHO_JUMP_M = 100          # ...after radar jumped up by more than this to get there
ECHO_MAX_S = 25.0          # longest dropout seen was 19 s; after this, believe the reading
OFFSET_LEARN_MAX_M = 40    # parked radar readings above this aren't believed (not really on the ground)
OFFSET_LEARN_STEP_M = 0.3  # re-learn only when the parked reading moved more than this
OFFSET_REST_SPEED = 0.02   # learn only while at rest: "landed" is already set while the ship settles after
OFFSET_REST_S = 1.0        # touchdown (~1 m) and still set while it rises on lift-off (~1.3 m; a slow lift-off
                           # creeps at 0.07-0.09 m/s). Parked ships read speed 0.00, held this long.


def _num(v):
    """Telemetry number or None (missing, or the 3.4e38 'no reading')."""
    if v is None:
        return None
    v = float(v)
    return None if v > NO_READING else v


def _get(d, *path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


@dataclass
class RadarOut:
    raw: float | None          # radar_altitude as sent (None = no reading)
    radar: float | None        # raw, but None during a dropout
    dropout: bool              # a dropout is in progress
    height: float | None       # metres above the ground: 0 when landed, gear height with the gear down,
                               # radar minus the parked offset (never below 0) with the gear up; None = unknown
    gear_down: bool            # gear DEPLOYING / DEPLOYED (radar measures from the gear)
    landed: bool
    ship: str | None           # class_name
    offset: float              # parked offset used for this ship (0 until learned)


class RadarTracker:
    def __init__(self, offsets=None):
        self.offsets = offsets if offsets is not None else {}   # class_name -> parked radar reading (m)
        self.offsets_changed = False                            # set when an offset was (re)learned
        self._echo = False
        self._prev = None
        self._since = 0.0
        self._rest_since = None                                 # when the ship came to rest on the ground

    def update(self, frame, now):
        fl = _get(frame, "vehicle", "state", "flight") or {}
        inst = fl.get("instruments") or {}
        state = fl.get("state") or {}
        ship = _get(frame, "vehicle", "state", "class_name")
        raw = _num(inst.get("radar_altitude"))
        alt = _num(inst.get("altitude"))
        gear = str(state.get("gear") or "RETRACTED").replace("VEHICLE_COMPONENT_DEPLOYMENT_STATE_", "")
        landed = bool(state.get("is_landed"))
        speed = _num(inst.get("speed"))

        # dropout filter (trackRadar)
        near = raw is not None and alt is not None and alt > ECHO_MIN_M and abs(raw - alt) < ECHO_TOL_M
        if not near:
            self._echo = False
            self._prev = raw
        else:
            if not self._echo and self._prev is not None and alt - self._prev > ECHO_JUMP_M:
                self._echo = True
                self._since = now
            if self._echo and now - self._since > ECHO_MAX_S:
                self._echo = False
            if not self._echo:
                self._prev = raw
        radar = None if self._echo else raw

        cls = ship or "?"
        if ship is None:                              # not in a vehicle: nothing to measure
            return RadarOut(raw, radar, self._echo, None, False, False, None, 0.0)

        # parked offset, learned on every landing while the ship is at rest
        if landed and speed is not None and speed < OFFSET_REST_SPEED:
            self._rest_since = now if self._rest_since is None else self._rest_since
        else:
            self._rest_since = None
        at_rest = self._rest_since is not None and now - self._rest_since >= OFFSET_REST_S
        if at_rest and radar is not None and radar < OFFSET_LEARN_MAX_M:
            if abs(self.offsets.get(cls, -99) - radar) > OFFSET_LEARN_STEP_M:
                self.offsets[cls] = round(radar * 10) / 10
                self.offsets_changed = True
        off = self.offsets.get(cls, 0.0)

        # The radar origin moves the moment the gear starts moving, not when it finishes:
        # RETRACTING already measures from the reference point (Connie 7.2 -> 21.9 m at the
        # start of RETRACTING), DEPLOYING already from the gear (287.1 -> 272.1 m).
        # (Recording 2026-12-09.)
        gear_down = gear in ("DEPLOYING", "DEPLOYED")
        if radar is None:
            height = None
        elif landed:
            height = 0.0
        elif gear_down:
            height = radar
        else:
            height = max(0.0, radar - off)
        return RadarOut(raw, radar, self._echo, height, gear_down, landed, ship, off)
