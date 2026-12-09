"""Replay a recording through bridge/radar.py and print what the radar did: dropouts, landings, gear moves,
learned parked offsets. For checking radar changes against real flights without the game.

    py tools/radar_replay.py recordings/flight-20261207-202931.jsonl
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
from radar import RadarTracker  # noqa: E402


def mmss(s):
    return f"{int(s // 60):3d}:{s % 60:04.1f}"


def main(path):
    tracker = RadarTracker()
    t0 = None
    prev = None
    drop_start = None
    drops = []
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        t0 = row["t"] if t0 is None else t0
        t = row["t"] - t0
        out = tracker.update(row.get("frame") or {}, row["t"])
        if prev is not None:
            if out.dropout and not prev.dropout:
                drop_start = (t, prev.radar, out.raw)
            if prev.dropout and not out.dropout:
                s, before, during = drop_start
                drops.append(t - s)
                print(f"{mmss(s)}  dropout {t - s:4.1f} s   radar {before:7.1f} -> {during:7.1f} (= sea level), "
                      f"back at {out.raw if out.raw is not None else float('nan'):7.1f}")
            if out.ship and out.landed != prev.landed:
                print(f"{mmss(t)}  {'LANDED' if out.landed else 'airborne'}  {out.ship}  radar {out.radar}")
            if out.ship and prev.ship and out.gear_down != prev.gear_down:
                print(f"{mmss(t)}  gear {'down' if out.gear_down else 'up'}   height {out.height}")
            if out.ship != prev.ship:
                print(f"{mmss(t)}  ship: {out.ship or '(none)'}")
        if tracker.offsets_changed:
            tracker.offsets_changed = False
            print(f"{mmss(t)}  parked offset {out.ship} = {tracker.offsets.get(out.ship)} m")
        prev = out
    print(f"\n{len(drops)} dropout(s)" + (f", {min(drops):.1f}-{max(drops):.1f} s" if drops else "")
          + f"; offsets {tracker.offsets}")


if __name__ == "__main__":
    main(sys.argv[1])
