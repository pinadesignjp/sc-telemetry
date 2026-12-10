"""Run a recording through the bridge's radar + callout logic and show (or play) what it would say.

    py tools\\callouts_replay.py recordings\\flight.jsonl            list the callouts and warnings
    py tools\\callouts_replay.py recordings\\flight.jsonl --play     also play them, in real time
    options: --speed 2 (faster), --start 100 (seconds), --sounds DIR (default: mfd\\callouts)

Nothing else runs: no bridge, no game, no panel. Uses the same code the bridge will use (radar.py,
callouts.py, audio.py), so what you hear here is what the cockpit will say.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bridge"))

from audio import Player                     # noqa: E402
from callouts import SLOTS, CalloutTracker   # noqa: E402
from radar import RadarTracker               # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="replay a recording through the callout logic")
    ap.add_argument("recording")
    ap.add_argument("--play", action="store_true", help="play the sounds, in real time")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--sounds", default=os.path.join(HERE, "..", "mfd", "callouts"))
    a = ap.parse_args()

    rows = [json.loads(line) for line in open(a.recording, encoding="utf-8") if line.strip()]
    if not rows:
        print("empty recording")
        return
    t0 = rows[0]["t"]
    clock = [0.0]                                    # the player follows the recording's time, so --speed
    player = Player(os.path.abspath(a.sounds), SLOTS, clock=lambda: clock[0])   # doesn't confuse "still playing"
    missing = [s for s in SLOTS if s not in player.available()]
    print(f"{len(rows)} frames, {rows[-1]['t'] - t0:.0f} s; sounds from {os.path.abspath(a.sounds)}"
          + (f" (missing: {', '.join(missing)})" if missing else ""))
    radar, calls = RadarTracker(), CalloutTracker(available=player.available())
    warn_was = None
    wall0, first = time.monotonic(), None
    for r in rows:
        now = r["t"] - t0
        clock[0] = now
        ro = radar.update(r["frame"], now)
        out = calls.update(r["frame"], ro, now)
        if now < a.start:
            continue
        if a.play:                                   # keep real time (scaled by --speed)
            first = now if first is None else first
            wait = (now - first) / a.speed - (time.monotonic() - wall0)
            if wait > 0:
                time.sleep(wait)
        warn = "CHECK GEAR" if out.check_gear else "SINK RATE" if out.sink_rate else None
        if warn != warn_was:
            print(f"{int(now // 60)}:{now % 60:04.1f}  warning: {warn or 'clear'}")
            warn_was = warn
        if out.play:
            h = "—" if out.height is None else f"{out.height:.1f} m"
            started = player.play(out.play) if a.play else True
            print(f"{int(now // 60)}:{now % 60:04.1f}  say {out.play:<10} height {h}"
                  + ("" if started else "  (skipped: a warning is still playing)"))
    if ro_off := radar.offsets:
        print("parked offsets learned:", ", ".join(f"{k} {v} m" for k, v in ro_off.items()))
    if a.play:
        time.sleep(1.5)                              # let the last sound finish


if __name__ == "__main__":
    main()
