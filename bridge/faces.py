"""Stream Deck key faces: what a key looks like, drawn as a 144x144 SVG.

A key shows one FIELD (a piece of telemetry: altitude, lights, O2...) in one STYLE (big number,
annunciator, two-state...). Each field lists the styles that suit it; the settings panel offers those.

Basic Style Guide: black key, condensed sans (Bahnschrift ships with
Windows), small spaced grey label on top, big value, small unit, tiny dim hint line only when the key
does something. White = plain value, green = on/active, amber = caution/in progress, red = warning,
dim grey = off. Full-bleed yellow/red with black text = "look at me" (waiting / warning).
"""
import math

from timers import COUNTDOWN_MIN, style_target
from timers import fmt as fmt_time

# ---------------------------------------------------------------- look
BG, WHITE, GREEN, AMBER, RED = "#000000", "#e6efe8", "#3cff6e", "#ffb000", "#ff4040"
LABEL, DIM, TRACK = "#9fb8a4", "#4a5a4e", "#1a221c"
OFF = "#3a463c"              # unlit / off state: darker than DIM - the LCD keys show DIM almost white
# Windows has Bahnschrift's narrower cut as its own family name; plain Bahnschrift is the fallback.
FONT = "'Bahnschrift SemiCondensed', Bahnschrift, 'Roboto Condensed', 'Arial Narrow', sans-serif"
COLORS = {"normal": WHITE, "good": GREEN, "caution": AMBER, "warn": RED, "off": OFF, "nodata": DIM}

# ---------------------------------------------------------------- tuning (same spirit as the MFD constants)
NO_READING = 1e30            # altitude / radar altitude 3.4e38 = "no reading" (space, stations)
SMART_ALT_AGL_M = 1000       # smart altitude shows radar (AGL) below this, sea level (ASL) above
RADAR_HOLD_S = 1.5           # keep the last good radar reading this long through glitch frames
SINK_CAUTION_MS = -5.0       # V/S amber when sinking faster than this near the ground...
SINK_WARN_MS = -10.0         # ...and full-bleed SINK RATE when faster than this...
SINK_NEAR_M = 150            # ...within this radar height (not landed)
BLINK_HZ = 1.0
VS_LEVEL_MS = 0.5            # V/S arrow key shows a dash (level) within +/- this


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _svg(body, bg=BG):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">'
            f'<rect width="144" height="144" fill="{bg}"/>{body}</svg>')


def _t(x, y, s, size, color, weight=600, anchor="middle", spacing=0):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}" letter-spacing="{spacing}">{esc(s)}</text>')


def _label(s, color=LABEL):
    """Small line on top. Longer ones ("FLIGHT TIMER") shrink so they stay on the key."""
    if not s:
        return ""
    n = len(s)
    size, spacing = (17, 2) if n <= 9 else (15, 1) if n <= 11 else (13.5, 0.5) if n <= 13 else (11, 0)
    return _t(72, 30, s, size, color, 600, spacing=spacing)


def _hint(s):
    return _t(72, 132, s, 13, DIM, 500) if s else ""


def _fit(s, sizes=((3, 52), (4, 48), (5, 44), (6, 38), (7, 33), (8, 29))):
    n = len(str(s))
    for limit, size in sizes:
        if n <= limit:
            return size
    return 25


def full_bleed(top, bottom, color):
    """Waiting (amber) / warning (red): whole key coloured, heavy black text."""
    return _svg(_t(72, 68, top, 28, BG, 900) + _t(72, 102, bottom, 28, BG, 900), bg=color)


def dim_message(top, bottom=""):
    """Nothing to show (on foot, no ship...): quiet text, no fill."""
    return _svg(_t(72, 68, top, 22, DIM, 600) + _t(72, 96, bottom, 22, DIM, 600))


BLANK = _svg("")


def flash(svg, color=WHITE):
    """Successful press: the normal face with a bright border for a moment."""
    border = f'<rect x="3" y="3" width="138" height="138" rx="18" fill="none" stroke="{color}" stroke-width="6"/>'
    return svg.replace("</svg>", border + "</svg>")


# ---------------------------------------------------------------- telemetry helpers
def _get(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def _vehicle(frame):
    return _get(frame, "vehicle", "state")


def _gauge_pct(g):
    if not isinstance(g, dict):
        return None
    cur, mx = g.get("current", 0.0), g.get("max", 0.0)
    if not mx:
        return None
    return max(0.0, min(100.0, 100.0 * cur / mx))


class Context:
    """Per-frame derived values that need history (radar glitch filter)."""

    def __init__(self):
        self.radar = None           # last good radar altitude
        self.radar_t = 0.0
        self.now = 0.0
        self.timers = lambda: {}    # set by the bridge: timers.Timers.state()

    def observe(self, frame, now):
        self.now = now
        ins = _get(frame, "vehicle", "state", "flight", "instruments") or {}
        r, a = ins.get("radar_altitude"), ins.get("altitude")
        good = r is not None and r < NO_READING
        # glitch seen low over a moon: radar jumps to the sea-level altitude for a frame or two
        if good and a is not None and a < NO_READING and r > 200 and abs(r - a) < 2.0:
            good = False
        if good:
            self.radar, self.radar_t = r, now
        elif now - self.radar_t > RADAR_HOLD_S:
            self.radar = None

    def radar_alt(self):
        return self.radar


# ---------------------------------------------------------------- field values
# A field's getter returns a Reading, or None for "nothing to show" (no ship, no actor...).
class Reading:
    def __init__(self, value=None, text=None, unit="", tone="normal", label=None, on=None,
                 alt_text=None, frac=None, alert=None, blink=False, pair=None):
        self.value, self.text, self.unit, self.tone = value, text, unit, tone
        self.label, self.on, self.alt_text, self.frac = label, on, alt_text, frac
        self.alert, self.blink, self.pair = alert, blink, pair


def _fmt_alt(m):
    if m is None:
        return "— —", ""
    if abs(m) >= 10000:
        return f"{m / 1000:.1f}", "km"
    return f"{int(round(m / 10.0) * 10):,}", "m"


def f_alt_smart(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    asl = _get(v, "flight", "instruments", "altitude")
    asl = asl if asl is not None and asl < NO_READING else None
    agl = cx.radar_alt()
    if agl is not None and agl < SMART_ALT_AGL_M:
        text, unit = _fmt_alt(agl)
        return Reading(text=text, unit=unit, label="ALT · AGL")
    text, unit = _fmt_alt(asl)
    return Reading(text=text, unit=unit, label="ALT · ASL", tone="normal" if asl is not None else "nodata")


def f_alt_asl(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    asl = _get(v, "flight", "instruments", "altitude")
    text, unit = _fmt_alt(asl if asl is not None and asl < NO_READING else None)
    return Reading(text=text, unit=unit, tone="normal" if asl is not None and asl < NO_READING else "nodata")


def f_radar(frame, cx):
    if not _vehicle(frame):
        return None
    r = cx.radar_alt()
    text, unit = _fmt_alt(r)
    tone = "nodata" if r is None else ("caution" if r < 150 else "normal")
    return Reading(text=text, unit=unit, tone=tone)


def f_vs(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    vs = _get(v, "flight", "instruments", "vertical_speed_indicator") or 0.0
    landed = _get(v, "flight", "state", "is_landed")
    q = round(vs * 2) / 2
    text = f"{abs(q):.1f}" if abs(q) < 100 else f"{abs(q):.0f}"
    r = cx.radar_alt()
    near = r is not None and r < SINK_NEAR_M and not landed
    tone, alert = "normal", None
    if near and vs < SINK_WARN_MS:
        tone = "warn"                     # the Alerts key shows SINK RATE
    elif near and vs < SINK_CAUTION_MS:
        tone = "caution"
    r = Reading(text=text, unit="m/s", tone=tone, alert=alert)
    r.value = vs
    r.arrow = "up" if q > 0 else ("down" if q < 0 else None)
    return r


def f_speed(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    s = _get(v, "flight", "instruments", "speed") or 0.0
    return Reading(text=f"{s:,.0f}", unit="m/s")


def f_heading(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    h = _get(v, "flight", "instruments", "heading") or 0.0
    return Reading(text=f"{int(round(h)) % 360:03d}°", unit="")


def f_g(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    g = _get(v, "flight", "instruments", "g_meter") or {}
    cur, mx = g.get("current", 0.0), g.get("max", 0.0)
    tone = "normal"
    if mx:
        tone = "warn" if abs(cur) >= mx * 0.95 else ("caution" if abs(cur) >= mx * 0.8 else "normal")
    return Reading(text=f"{cur:.1f}", unit="G", tone=tone, frac=(abs(cur) / mx if mx else None))


def _fuel(key):
    def f(frame, cx):
        v = _vehicle(frame)
        if not v:
            return None
        x = _get(v, "flight", "instruments", key)
        if x is None:                     # not sent (quantum_fuel never appears on 4.10): say so, don't fake 0 %
            return Reading(text="— —", unit="", tone="nodata", frac=0.0)
        pct = x * 100 if x <= 1.0 else x
        tone = "warn" if pct < 10 else ("caution" if pct < 25 else "normal")
        return Reading(text=f"{pct:.0f}", unit="%", tone=tone, frac=pct / 100)
    return f


def f_boost(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    b = _get(v, "flight", "instruments", "boost") or {}
    pct = (b.get("reserves") or 0.0)
    pct = pct * 100 if pct <= 1.0 else pct
    tone = "warn" if b.get("critical") else ("good" if b.get("engaged") else "normal")
    return Reading(text=f"{pct:.0f}", unit="%", tone=tone, frac=pct / 100)


DEP = "VEHICLE_COMPONENT_DEPLOYMENT_STATE_"


def _deploy(key, down_word, up_word):
    def f(frame, cx):
        v = _vehicle(frame)
        if not v:
            return None
        st = (_get(v, "flight", "state", key) or "").replace(DEP, "")
        if st == "DEPLOYED":
            return Reading(text=down_word, on=True, tone="good", alt_text=up_word)
        if st in ("DEPLOYING", "RETRACTING"):
            r = Reading(text="TRANSIT", on=True, tone="caution", alt_text="", blink=True)
            r.target = st == "DEPLOYING"          # where it's going: down / on (for SC Icon keys)
            return r
        if st == "RETRACTED":
            return Reading(text=up_word, on=False, tone="normal", alt_text=down_word)
        return Reading(text="N/A", on=False, tone="off", alt_text="")
    return f


def _avail(key, on_word, off_word):
    """IFCS settings: Availability.enabled (proto3: missing = off)."""
    def f(frame, cx):
        v = _vehicle(frame)
        if not v:
            return None
        on = bool(_get(v, "flight", "settings", key, "enabled"))
        return Reading(text=on_word if on else off_word, alt_text=off_word if on else on_word,
                       on=on, tone="good" if on else "off")
    return f


def f_coupled(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    on = bool(_get(v, "flight", "settings", "ifcs_coupled", "enabled"))     # true = coupled (confirmed)
    if on:
        return Reading(text="COUPLED", alt_text="DECOUPLED", on=True, tone="good")
    return Reading(text="DECOUPLED", alt_text="COUPLED", on=True, tone="caution")   # amber, like the MFD


def f_lights(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    on = bool(v.get("lights_enabled"))
    return Reading(text="ON" if on else "OFF", alt_text="OFF" if on else "ON", on=on, tone="good" if on else "off")


def f_landed(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    on = bool(_get(v, "flight", "state", "is_landed"))
    return Reading(text="LANDED" if on else "AIRBORNE", alt_text="AIRBORNE" if on else "LANDED", on=on,
                   tone="good" if on else "normal")


def f_gimbals(frame, cx):
    if not _vehicle(frame):
        return None
    locked = bool(_get(frame, "weapons", "settings", "gimbals_locked"))
    return Reading(text="FIXED" if locked else "GIMBAL", alt_text="GIMBAL" if locked else "FIXED",
                   on=not locked, tone="good" if not locked else "normal")


def _gunner(frame):
    return str(_get(frame, "actor", "state", "crew_role") or "").endswith("GUNNER")


def _cm_amount(frame, kind):
    """Count left, or None when the seat doesn't say (turret seats never send amounts; a missing
    amount in a pilot seat is a real 0, proto3 leaves zeros out)."""
    if _gunner(frame):
        for c in _get(frame, "weapons", "countermeasures") or []:
            if c.get("type") == "COUNTERMEASURE_TYPE_" + kind and "amount" in c:
                return int(c["amount"])
        return None
    for c in _get(frame, "weapons", "countermeasures") or []:
        if c.get("type") == "COUNTERMEASURE_TYPE_" + kind:
            return int(c.get("amount", 0))
    return 0


def _cm_tone(n):
    if n is None:
        return "nodata"
    return "warn" if n == 0 else ("caution" if n < 5 else "normal")


def _cm_text(n):
    return "— —" if n is None else str(n)


def _cm(kind):
    def f(frame, cx):
        if not _vehicle(frame):
            return None
        n = _cm_amount(frame, kind)
        return Reading(text=_cm_text(n), tone=_cm_tone(n))
    return f


def f_cm_pair(frame, cx):
    if not _vehicle(frame):
        return None
    d, n = _cm_amount(frame, "DECOY"), _cm_amount(frame, "NOISE")
    short = lambda x: "—" if x is None else str(x)        # a single dash: "— —" reads as a cross next to the divider
    return Reading(pair=(("DECOY", short(d), _cm_tone(d)), ("NOISE", short(n), _cm_tone(n))))


def f_light_amp(frame, cx):
    """Turret light amplification. The turret section only shows up in manned turrets, and the
    flag is left out while it's off."""
    t = frame.get("turret")
    if t is None and not _gunner(frame):
        return None
    on = bool((t or {}).get("light_amplification"))
    return Reading(text="ON" if on else "OFF", alt_text="OFF" if on else "ON", on=on, tone="good" if on else "off")


def _power(key):
    def f(frame, cx):
        v = _vehicle(frame)
        if not v:
            return None
        on = bool(_get(v, "power", key))
        return Reading(text="ON" if on else "OFF", alt_text="OFF" if on else "ON", on=on, tone="good" if on else "off")
    return f


def f_nav_mode(frame, cx):
    v = _vehicle(frame)
    if not v:
        return None
    mm = _get(v, "master_mode", "mode")
    if mm:                                        # 5.0
        nav = mm.endswith("NAVIGATION")
        spooled = bool(_get(v, "master_mode", "spooled"))
    else:                                         # 4.10: QDRV annunciator not OFF = NAV mode
        q = _get(v, "annunciators", "qdrv") or ""
        nav = bool(q) and not q.endswith("OFF") and not q.endswith("UNSPECIFIED")
        spooled = False
    if nav:
        if not mm:                                # 4.10 has no spool info: NAV is just NAV
            return Reading(text="NAV", alt_text="SCM", on=True, tone="good")
        return Reading(text="NAV", alt_text="SCM", on=True, tone="good" if spooled else "caution",
                       label="NAV · SPOOLED" if spooled else None)
    return Reading(text="SCM", alt_text="NAV", on=False, tone="normal")


def _vital(key, low_c, low_w):
    def f(frame, cx):
        g = _get(frame, "actor", "vitals", key)
        pct = _gauge_pct(g)
        if pct is None:
            return None
        tone = "warn" if pct < low_w else ("caution" if pct < low_c else "normal")
        return Reading(text=f"{pct:.0f}", unit="%", tone=tone, frac=pct / 100)
    return f


def f_food_water(frame, cx):
    rows = []
    for key, word in (("hunger", "FOOD"), ("thirst", "WATER")):
        pct = _gauge_pct(_get(frame, "actor", "vitals", key))
        if pct is None:
            return None
        tone = "warn" if pct < 10 else ("caution" if pct < 25 else "normal")
        rows.append((word, f"{pct:.0f}", tone, pct / 100))
    return Reading(pair=tuple(rows))


def f_heart(frame, cx):
    hr = _get(frame, "actor", "vitals", "heart_rate")
    if not hr:
        return None
    tone = "warn" if hr > 150 else ("caution" if hr > 120 else "normal")
    return Reading(text=f"{hr:.0f}", unit="bpm", tone=tone)


# ---- environment (where you're standing) ----
# Tones are a first guess, not game rules: nobody knows yet what a suit is rated for.
def _vitals(frame):
    v = _get(frame, "actor", "vitals")
    return v if isinstance(v, dict) else None


def f_out_temp(frame, cx):
    env = _get(frame, "actor", "environment")
    if not isinstance(env, dict):
        return None
    c = env.get("external_temperature", 0.0)     # proto3: exactly 0 °C is left out
    if c <= -250:
        return Reading(text="VACUUM", tone="warn")
    tone = "warn" if (c < -40 or c > 70) else ("caution" if (c < -10 or c > 45) else "normal")
    return Reading(text=f"{c:.0f}", unit="°C", tone=tone)


def f_pressure(frame, cx):
    v = _vitals(frame)
    if v is None:
        return None
    p = v.get("pressure", 0.0)                   # 1.0 indoors, ~0.01 on Daymar, left out at 0
    tone = "warn" if p < 0.5 else ("caution" if p < 0.8 else "normal")
    return Reading(text=f"{p:.2f}", unit="", tone=tone, frac=min(1.0, p))


def f_gravity(frame, cx):
    v = _vitals(frame)
    if v is None:
        return None
    g = v.get("gravity", 0.0)                    # 1.0 in ships / stations, 0.36 on Daymar, left out at 0
    if g < 0.05:
        return Reading(text="ZERO G", tone="caution")
    return Reading(text=f"{g:.2f}", unit="g", tone="normal")


def f_breathable(frame, cx):
    env = _get(frame, "actor", "environment")
    if not isinstance(env, dict):
        return None
    on = bool(env.get("breathable_atmosphere"))
    return Reading(text="AIR OK" if on else "NO AIR", alt_text="NO AIR" if on else "AIR OK", on=on,
                   tone="good" if on else "caution")


def f_body_temp(frame, cx):
    v = _vitals(frame)
    if v is None or "body_temperature" not in v:
        return None
    g = v["body_temperature"]                    # a gauge {current, max} like health, not a plain number
    if isinstance(g, dict) and "current" not in g:
        return None                              # 0 °C body temperature isn't a reading, it's no reading
    c = g["current"] if isinstance(g, dict) else float(g)
    tone = "warn" if (c < 33 or c > 40) else ("caution" if (c < 35 or c > 38.5) else "normal")
    return Reading(text=f"{c:.1f}", unit="°C", tone=tone)


# characters -> size: 9:59 and 59:59 share one (no jump at ten minutes), hours step down; leaves room for wide fonts
TIMER_SIZES = ((5, 38), (7, 30), (8, 26))


def _timer(key):
    """Running = green, stopped = white, stopwatch at zero = off, no flight yet = no data."""
    def f(frame, cx):
        t = cx.timers().get(key) or {}
        secs = t.get("elapsed")
        if secs is None:
            return Reading(text="— —", tone="nodata")
        tone = "good" if t.get("running") else ("normal" if secs > 0 else "off")
        r = Reading(text=fmt_time(secs), tone=tone)
        r.size = _fit(r.text, TIMER_SIZES)
        r.value = secs
        return r
    return f


def f_on_foot(frame, cx):
    loc = (_get(frame, "actor", "state", "locomotion") or "").replace("ACTOR_LOCOMOTION_STATE_", "")
    if not loc:
        return None
    words = {"SEATED": "SEATED", "ON_FOOT": "ON FOOT", "EVA": "EVA"}
    return Reading(text=words.get(loc, loc), tone="caution" if loc == "EVA" else "normal")


# ---------------------------------------------------------------- styles
def _small_arrow(direction, cx, cy, color):
    """A direction triangle as a shape, so it never depends on the font."""
    if direction == "up":
        pts = f"{cx},{cy - 9} {cx + 9},{cy + 7} {cx - 9},{cy + 7}"
    else:
        pts = f"{cx},{cy + 9} {cx + 9},{cy - 7} {cx - 9},{cy - 7}"
    return f'<polygon points="{pts}" fill="{color}"/>'


def st_value(r, label, hint, now):
    color = COLORS.get(r.tone, WHITE)
    body = _label(r.label or label)
    arrow = getattr(r, "arrow", None)
    if arrow:                             # arrow on the left, number in the space to its right
        body += _small_arrow(arrow, 22, 78, color)
        body += _t(82, 92, r.text, _fit(r.text, ((3, 44), (4, 38), (5, 32))), color, 700)
        body += _t(72, 114, r.unit, 15, LABEL, 500)
        return _svg(body + _hint(hint))
    size = getattr(r, "size", None) or _fit(r.text)
    if len(r.text or "") >= 5 and any(ch.isalpha() for ch in r.text):
        size = int(size * 0.8)            # words (VACUUM, ZERO G) run wider than digits
    body += _t(72, 92 if r.unit else 96, r.text, size, color, 700)
    if r.unit:
        body += _t(72, 114, r.unit, 15, LABEL, 500)
    return _svg(body + _hint(hint))


def st_bar(r, label, hint, now):
    color = COLORS.get(r.tone, WHITE)
    frac = max(0.0, min(1.0, r.frac if r.frac is not None else 0.0))
    body = _label(r.label or label)
    size = _fit(r.text, ((3, 48), (4, 42), (5, 36)))
    unit = f'<tspan font-size="17" fill="{LABEL}" font-weight="500" dx="4">{esc(r.unit)}</tspan>' if r.unit else ""
    body += (f'<text x="72" y="86" fill="{color}" font-family="{FONT}" font-size="{size}" font-weight="700" '
             f'text-anchor="middle">{esc(r.text)}{unit}</text>')
    bar_color = GREEN if r.tone in ("normal", "good") else color
    body += f'<rect x="18" y="100" width="108" height="8" rx="4" fill="{TRACK}"/>'
    if frac > 0:
        body += f'<rect x="18" y="100" width="{max(8, 108 * frac):.0f}" height="8" rx="4" fill="{bar_color}"/>'
    return _svg(body + _hint(hint))


def st_annunciator(r, label, hint, now):
    lit = bool(r.on)
    if r.blink and int(now * 2 * BLINK_HZ) % 2:
        lit = False
    color = COLORS.get(r.tone, GREEN) if lit else OFF
    word = label or r.text
    body = f'<rect x="20" y="56" width="104" height="5" rx="2" fill="{color}"/>'
    body += _t(72, 96, word, _fit(word, ((4, 34), (6, 30), (8, 24), (10, 20))), color, 700)
    return _svg(body + _hint(hint))


def st_twostate(r, label, hint, now):
    color = COLORS.get(r.tone, GREEN)
    if r.blink and int(now * 2 * BLINK_HZ) % 2:
        color = DIM
    body = _label(r.label or label)
    body += _t(72, 78, r.text, _fit(r.text, ((4, 32), (6, 30), (8, 26), (10, 22))), color, 700)
    if r.alt_text:                        # the other state is always quieter than the current one
        body += _t(72, 106, r.alt_text, 17, OFF if r.tone == "off" else DIM, 600)
    return _svg(body + _hint(hint))


def st_status(r, label, hint, now):
    color = COLORS.get(r.tone, WHITE)
    if r.blink and int(now * 2 * BLINK_HZ) % 2:
        color = DIM
    body = _label(r.label or label)
    body += _t(72, 90, r.text, _fit(r.text, ((4, 34), (6, 30), (8, 26), (10, 22))), color, 700)
    return _svg(body + _hint(hint))


def st_dual(r, label, hint, now):
    if not r.pair:
        return st_value(r, label, hint, now)
    (l1, v1, t1), (l2, v2, t2) = r.pair
    body = _t(40, 30, l1, 15, LABEL, 600, spacing=1) + _t(104, 30, l2, 15, LABEL, 600, spacing=1)
    body += _t(40, 86, v1, _fit(v1, ((2, 42), (3, 36), (4, 28))), COLORS.get(t1, WHITE), 700)
    body += _t(104, 86, v2, _fit(v2, ((2, 42), (3, 36), (4, 28))), COLORS.get(t2, WHITE), 700)
    body += f'<line x1="72" y1="44" x2="72" y2="98" stroke="{DIM}" stroke-width="2"/>'
    return _svg(body + _hint(hint))


def st_stacked(r, label, hint, now):
    """Two readings over/under: label left, value right, thin bar under each (when there's a fraction)."""
    if not r.pair:
        return st_value(r, label, hint, now)
    body = ""
    for i, row in enumerate(r.pair):
        word, value, tone = row[0], row[1], row[2]
        frac = row[3] if len(row) > 3 else None
        y = 50 + i * 50
        color = COLORS.get(tone, WHITE)
        body += _t(14, y, word, 13, LABEL, 600, anchor="start", spacing=0.5)
        unit = f'<tspan font-size="13" fill="{LABEL}" font-weight="500" dx="1">%</tspan>' if frac is not None else ""
        body += (f'<text x="130" y="{y + 2}" fill="{color}" font-family="{FONT}" font-size="28" font-weight="700" '
                 f'text-anchor="end">{esc(value)}{unit}</text>')
        if frac is not None:
            f = max(0.0, min(1.0, frac))
            bar = GREEN if tone in ("normal", "good") else color
            body += f'<rect x="14" y="{y + 9}" width="116" height="5" rx="2.5" fill="{TRACK}"/>'
            if f > 0:
                body += f'<rect x="14" y="{y + 9}" width="{max(5, 116 * f):.0f}" height="5" rx="2.5" fill="{bar}"/>'
    return _svg(body + _hint(hint))


def st_arrow(r, label, hint, now):
    """Just direction: big triangle up / down, or a dash when level. Colour follows the field's tone."""
    color = COLORS.get(r.tone, WHITE)
    v = r.value or 0.0
    if abs(v) < VS_LEVEL_MS:
        shape = f'<rect x="30" y="64" width="84" height="16" rx="4" fill="{LABEL}"/>'
    elif v > 0:
        shape = f'<polygon points="72,22 124,108 20,108" fill="{color}"/>'
    else:
        shape = f'<polygon points="72,122 124,36 20,36" fill="{color}"/>'
    return _svg(shape + _hint(hint))


def st_gear(r, label, hint, now):
    fill = bool(r.on)
    color = COLORS.get(r.tone, WHITE)
    if r.blink and int(now * 2 * BLINK_HZ) % 2:
        fill = False
    boxes = ""
    for x, y in ((60, 20), (32, 50), (88, 50)):
        boxes += (f'<rect x="{x}" y="{y}" width="24" height="24" rx="4" stroke="{color}" stroke-width="3" '
                  f'fill="{color if fill else "none"}"/>')
    return _svg(boxes + _t(72, 108, r.text, 26, color, 700) + _hint(hint))


def _st_down(target):
    """A stopwatch shown as what's left of target seconds: amber for the last 10, then red and counting over."""
    def st(r, label, hint, now):
        left = target - (r.value or 0.0)
        r.text = fmt_time(math.ceil(left)) if left > 0 else "+" + fmt_time(-left)
        r.size = _fit(r.text, TIMER_SIZES)
        if left <= 0:
            r.tone = "warn"
        elif left <= 10 and r.tone == "good":
            r.tone = "caution"
        return st_value(r, label, hint, now)
    return st


STYLES = {
    "value": ("Big number", st_value),
    "bar": ("Number + bar", st_bar),
    "twostate": ("Both states", st_twostate),
    "annunciator": ("Annunciator", st_annunciator),
    "status": ("Status word", st_status),
    "dual": ("Two values", st_dual),
    "stacked": ("Two values, stacked", st_stacked),
    "arrow": ("Arrow only", st_arrow),
    "gear": ("Gear lights", st_gear),
    "up": ("Count up", st_value),
    **{f"down{m}": (f"Count down from {m} min", _st_down(style_target(f"down{m}"))) for m in COUNTDOWN_MIN},
}


def st_button(label, hint):
    """A key with no telemetry: just its label."""
    word = label or "—"
    lines = word.split("|")[:2]
    if len(lines) == 1:
        return _svg(_t(72, 84, lines[0], _fit(lines[0], ((4, 34), (6, 30), (8, 24), (10, 20))), WHITE, 700) + _hint(hint))
    return _svg(_t(72, 68, lines[0], 26, WHITE, 700) + _t(72, 98, lines[1], 26, WHITE, 700) + _hint(hint))


# ---------------------------------------------------------------- field registry
# id: (group, label shown on the key, getter, styles (first = default))
NUM, TOG = ["value", "status"], ["twostate", "annunciator", "status"]
COUNT = ["up"] + [f"down{m}" for m in COUNTDOWN_MIN]
FIELDS = {
    "none":         ("General", "",         None,                    ["button"]),
    "alerts":       ("General", "ALERTS",   None,                    ["alert"]),
    "gear":         ("Flight", "GEAR",      _deploy("gear", "DOWN", "UP"), ["gear", "twostate", "annunciator", "status"]),
    "alt_smart":    ("Flight", "ALT",       f_alt_smart,             NUM),
    "alt_asl":      ("Flight", "ALT · ASL", f_alt_asl,               NUM),
    "radar_alt":    ("Flight", "RADAR ALT", f_radar,                 NUM),
    "vs":           ("Flight", "V/S",       f_vs,                    ["value", "status", "arrow"]),
    "speed":        ("Flight", "SPEED",     f_speed,                 NUM),
    "heading":      ("Flight", "HEADING",   f_heading,               NUM),
    "g":            ("Flight", "G",         f_g,                     ["value", "bar"]),
    "boost":        ("Flight", "BOOST",     f_boost,                 ["bar", "value"]),
    "hydrogen":     ("Flight", "HYDROGEN",  _fuel("hydrogen_fuel"),  ["bar", "value"]),
    "quantum_fuel": ("Flight", "QT FUEL",   _fuel("quantum_fuel"),   ["bar", "value"]),
    "vtol":         ("Flight", "VTOL",      _deploy("vtol", "ON", "OFF"), TOG),
    "landed":       ("Flight", "",          f_landed,                ["status", "twostate", "annunciator"]),
    "nav_mode":     ("Flight", "MODE",      f_nav_mode,              ["twostate", "annunciator", "status"]),
    "lights":       ("Flight", "LIGHTS",    f_lights,                ["annunciator", "twostate", "status"]),
    "coupled":      ("IFCS", "FLIGHT",      f_coupled, TOG),
    "cruise":       ("IFCS", "CRUISE",      _avail("ifcs_cruise_mode", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "speed_limiter": ("IFCS", "SPD LIM",    _avail("ifcs_speed_limiter", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "esp":          ("IFCS", "ESP",         _avail("ifcs_esp", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "gsafe":        ("IFCS", "G-SAFE",      _avail("ifcs_g_safe", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "prox":         ("IFCS", "PROX",        _avail("ifcs_proximity_assist", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "grav_comp":    ("IFCS", "G-COMP",      _avail("ifcs_gravity_compensation", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "stability":    ("IFCS", "STAB",        _avail("ifcs_stability", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "wind_comp":    ("IFCS", "WIND",        _avail("ifcs_wind_compensation", "ON", "OFF"), ["annunciator", "twostate", "status"]),
    "gimbals":      ("Weapons", "WEAPONS",  f_gimbals,               TOG),
    "decoy":        ("Weapons", "DECOY",    _cm("DECOY"),            ["value"]),
    "noise":        ("Weapons", "NOISE",    _cm("NOISE"),            ["value"]),
    "countermeasures": ("Weapons", "",      f_cm_pair,               ["dual", "stacked"]),
    "o2":           ("Body", "O₂",          _vital("oxygen", 50, 25), ["bar", "value"]),
    "health":       ("Body", "HEALTH",      _vital("health", 50, 25), ["bar", "value"]),
    "food":         ("Body", "FOOD",        _vital("hunger", 25, 10), ["bar", "value"]),
    "water":        ("Body", "WATER",       _vital("thirst", 25, 10), ["bar", "value"]),
    "food_water":   ("Body", "",            f_food_water,            ["stacked"]),
    "heart":        ("Body", "HEART",       f_heart,                 ["value"]),
    "body_temp":    ("Body", "BODY TEMP",   f_body_temp,             ["value"]),
    "locomotion":   ("Body", "STATE",       f_on_foot,               ["status"]),
    "out_temp":     ("Environment", "OUTSIDE", f_out_temp,           ["value"]),
    "pressure":     ("Environment", "PRESSURE", f_pressure,          ["value", "bar"]),
    "gravity":      ("Environment", "GRAVITY", f_gravity,            ["value"]),
    "breathable":   ("Environment", "AIR",  f_breathable,            ["twostate", "annunciator", "status"]),
    "light_amp":    ("Turret", "LIGHT AMP", f_light_amp,             TOG),
    "stopwatch":    ("Timers", "STOPWATCH", _timer("stopwatch"),     COUNT),
    "stopwatch2":   ("Timers", "STOPWATCH 2", _timer("stopwatch2"),  COUNT),
    "stopwatch3":   ("Timers", "STOPWATCH 3", _timer("stopwatch3"),  COUNT),
    "flight_time":  ("Timers", "FLT TIME",  _timer("flight"),        NUM),
}
HUB_FIELDS = {"stopwatch", "stopwatch2", "stopwatch3"}              # the hub's own: shown with or without telemetry
for _k, _lbl in (("powerplants", "POWER"), ("engines", "ENGINES"), ("weapons", "WPN PWR"), ("shield_generators", "SHIELDS"),
                 ("coolers", "COOLERS"), ("life_support", "LIFE SUP"), ("sensors", "SENSORS"),
                 ("shield_emitters", "EMITTERS"), ("gravity_generators", "GRAV GEN")):
    FIELDS["power_" + _k] = ("Power", _lbl, _power(_k), ["annunciator", "twostate", "status"])

FIELD_NAMES = {
    "none": "Nothing (plain button)", "alerts": "Alerts (the one key that shouts)", "gear": "Landing gear", "alt_smart": "Altitude (AGL low, ASL high)",
    "alt_asl": "Altitude above sea level", "radar_alt": "Radar altitude", "vs": "Vertical speed",
    "speed": "Speed", "heading": "Heading", "g": "G load", "boost": "Boost reserve", "hydrogen": "Hydrogen fuel",
    "quantum_fuel": "Quantum fuel", "vtol": "VTOL", "landed": "Landed / airborne", "nav_mode": "NAV / SCM mode",
    "lights": "Lights", "coupled": "Coupled / decoupled", "cruise": "Cruise control", "speed_limiter": "Speed limiter",
    "esp": "ESP", "gsafe": "G-safe", "prox": "Proximity assist", "grav_comp": "Gravity compensation",
    "stability": "Stability", "wind_comp": "Wind compensation", "gimbals": "Gimbals (fixed / gimbal)", "decoy": "Decoys left", "noise": "Noise left",
    "countermeasures": "Decoy + noise", "o2": "Oxygen", "health": "Health", "food": "Food", "water": "Water", "food_water": "Food + water",
    "heart": "Heart rate", "locomotion": "Seated / on foot / EVA", "body_temp": "Body temperature",
    "out_temp": "Outside temperature", "pressure": "Pressure", "gravity": "Gravity (ZERO G)",
    "breathable": "Breathable air", "light_amp": "Light amplification",
    "stopwatch": "Stopwatch 1", "stopwatch2": "Stopwatch 2", "stopwatch3": "Stopwatch 3",
    "flight_time": "Flight time (take-off to landing)",
}


POWER_NAMES = {"powerplants": "power plants", "engines": "engines", "weapons": "weapons", "coolers": "coolers",
               "life_support": "life support", "gravity_generators": "gravity generators", "sensors": "sensors",
               "shield_generators": "shield generators", "shield_emitters": "shield emitters"}


def field_name(fid):
    if fid in FIELD_NAMES:
        return FIELD_NAMES[fid]
    if fid.startswith("power_"):
        return "Power: " + POWER_NAMES.get(fid[6:], fid[6:].replace("_", " "))
    return fid


ON_OFF_STYLES = {"twostate", "annunciator", "gear"}


def catalog_fields():
    out = []
    for fid, (group, label, _, styles) in FIELDS.items():
        out.append({"id": fid, "name": field_name(fid), "group": group, "styles": styles,
                    "onoff": bool(ON_OFF_STYLES & set(styles)),     # usable to switch an SC Icon key
                    "transit": fid in TRANSIT_FIELDS})              # has a moving state (SC Icon's "while moving")
    return out


def situation(message):
    """Where the player is, for automatic Stream Deck pages: "flight" (seated, not a gunner),
    "gunner" (seated in a turret / gunner seat), "foot" (on foot or EVA), None (no telemetry).

    Gunner, any of:
      - crew role GUNNER (manned turrets, e.g. Perseus MannedTurret_Top / _Bottom)
      - seat name mentions a gunner or turret: remote turret stations report crew role CREW, not
        GUNNER (4.10, Constellation Mk V: Gunner_SeatDashboard / Gunner_Right_SeatDashboard)
      - a "turret" section in the frame (sent while a turret is being operated)"""
    if "frame" not in message or message.get("status") != "live":
        return None
    frame = message["frame"]
    st = _get(frame, "actor", "state") or {}
    loc = str(st.get("locomotion") or "").replace("ACTOR_LOCOMOTION_STATE_", "")
    if loc in ("ON_FOOT", "EVA"):
        return "foot"
    if loc == "SEATED":
        seat = str(st.get("seat_name") or "").lower()
        if (str(st.get("crew_role") or "").endswith("GUNNER") or "gunner" in seat or "turret" in seat
                or "turret" in frame):
            return "gunner"
        return "flight"
    return None


TRANSIT_FIELDS = {"gear", "vtol"}       # fields with a real "moving" state (SC Icon's "while moving")


def field_on(fid, message, cx):
    """True / False for an on/off field (SC Icon keys), None when there's nothing to go on."""
    return field_state(fid, message, cx)[0]


def field_state(fid, message, cx):
    """(on, moving, target) for SC Icon keys. moving = gear / VTOL deploying or retracting; target =
    where it's heading (True = down / on). on is None when there's nothing to go on."""
    if fid not in FIELDS or FIELDS[fid][2] is None or "frame" not in message or message.get("status") != "live":
        return None, False, None            # "none" / "alerts" have no value to switch an icon on
    r = FIELDS[fid][2](message["frame"], cx)
    if r is None:
        return None, False, None
    if fid == "coupled":                  # the key face lights both states; for an icon, coupled = on
        return r.text == "COUPLED", False, None
    target = getattr(r, "target", None)
    return (r.on if isinstance(r.on, bool) else None), target is not None, target


def catalog_styles():
    return ([{"id": k, "name": v[0]} for k, v in STYLES.items()]
            + [{"id": "button", "name": "Plain button"}, {"id": "alert", "name": "Alert"}])


# ---------------------------------------------------------------- render
# ---------------------------------------------------------------- alerts
# Everything that should grab you goes to the Alerts key, highest priority first.
FAIL_WORDS = {"SC not in front": ("SC NOT", "IN FRONT"), "unbound": ("NOT", "BOUND"),
              "unknown action": ("UNKNOWN", "ACTION"), "dry run": ("TEST", "MODE"), "bad keys": ("BAD", "KEYS")}


def current_alert(message, cx, now, failure=None):
    """(top, bottom, colour) or None."""
    status = message.get("status")
    if status in ("no-game", "starting"):
        return ("NO", "GAME", AMBER)
    if status == "connected" and message.get("note") == "quiet":
        return ("TELEM", "OFF?", AMBER)        # 5.0: connected, no data - Game Telemetry off in SC's FOIP options
    if status == "connected" or "frame" not in message:
        return ("SPAWN", "IN", AMBER)
    if failure and now < failure[1]:
        top, bottom = FAIL_WORDS.get(failure[0], ("PRESS", "FAILED"))
        return (top, bottom, AMBER if failure[0] == "dry run" else RED)
    frame = message["frame"]
    v = _vehicle(frame)
    if v:
        vs = _get(v, "flight", "instruments", "vertical_speed_indicator") or 0.0
        r = cx.radar_alt()
        if r is not None and r < SINK_NEAR_M and vs < SINK_WARN_MS and not _get(v, "flight", "state", "is_landed"):
            return ("SINK", "RATE", RED)
    for key, word, warn in (("oxygen", "OXYGEN", 25), ("health", "HEALTH", 25)):
        pct = _gauge_pct(_get(frame, "actor", "vitals", key))
        if pct is not None and pct < warn:
            return ("LOW", word, RED)
    if v:
        h2 = _get(v, "flight", "instruments", "hydrogen_fuel")
        if h2 is not None and (h2 * 100 if h2 <= 1 else h2) < 10:
            return ("LOW", "FUEL", RED)
    return None


def st_alert(alert, label):
    if alert:
        return full_bleed(alert[0], alert[1], alert[2])
    return _svg(_t(72, 80, label or "ALERTS", 17, DIM, 600, spacing=2))     # all quiet


def render(settings, message, cx, now, failure=None):
    """The face for one key. settings: field, style, label, hint (+ tap/hold, used for the default hint).
    failure: (why, until) of the last failed press, for the Alerts key."""
    status = message.get("status")
    fid = settings.get("field") or "none"
    label_override = (settings.get("label") or "").strip()
    raw_hint = settings.get("hint") or ""
    hint = "" if raw_hint and not raw_hint.strip() else (raw_hint.strip() or _auto_hint(settings))  # " " = no hint
    if fid == "none":
        return st_button(label_override, hint)
    if fid == "alerts":
        return st_alert(current_alert(message, cx, now, failure), label_override)
    if fid not in FIELDS:
        return st_button("FIELD?|" + fid[:8].upper(), "")
    if fid not in HUB_FIELDS and (status in ("no-game", "starting", "connected") or "frame" not in message):
        return BLANK                      # no telemetry: stay dark, the Alerts key says why
    group, label, getter, styles = FIELDS[fid]
    style = settings.get("style") or styles[0]
    if style not in styles:
        style = styles[0]
    r = getter(message.get("frame") or {}, cx)
    if r is None:
        name = label_override or label or field_name(fid).upper()
        why = {"Body": "—", "Environment": "—", "Turret": "NO TURRET"}.get(group, "NO SHIP")
        return dim_message(name[:10], why)
    if label_override:
        r.label = None                    # your label beats the automatic one (e.g. ALT · AGL)
    return STYLES[style][1](r, label_override or label, hint, now)


def _auto_hint(settings):
    tap, hold = settings.get("tap"), settings.get("hold")
    if tap and hold:
        return "tap · hold"
    if hold:
        return "hold"
    if tap:
        return "tap"
    return ""
