"""Run a recording through the flight timer and list the flights it finds.

    py tools\\timers_replay.py recordings\\session.jsonl

Nothing else runs: no bridge, no game. Uses the same code as the bridge (timers.py). Every short is_landed change
that was NOT counted is listed too, so the hold times (TAKEOFF_HOLD_S / LANDING_HOLD_S) can be checked.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bridge"))

from timers import FlightTimer, fmt          # noqa: E402


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    flight, t0, t, flights = FlightTimer(), None, 0.0, 0
    ship = landed = since = None
    with open(sys.argv[1], encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            t0 = row["t"] if t0 is None else t0
            t = row["t"] - t0
            v = (row["frame"].get("vehicle") or {}).get("state") or {}
            if v:
                now_landed = bool(((v.get("flight") or {}).get("state") or {}).get("is_landed"))
                name = v.get("class_name") or "?"
                if name != ship:
                    print(f"{fmt(t):>8}  in {name} ({'landed' if now_landed else 'not landed'})")
                elif now_landed != landed and t - since < 3.0:
                    print(f"{fmt(t):>8}    short: {'landed' if landed else 'off the ground'} for {t - since:.1f} s")
                if name != ship or now_landed != landed:
                    ship, landed, since = name, now_landed, t
            event = flight.update(row["frame"], t)
            if event == "takeoff":
                print(f"{fmt(t - flight.elapsed(t)):>8}  TAKE-OFF  {ship}")
            elif event:
                flights += 1
                print(f"{fmt(t):>8}  {'LANDED' if event == 'landing' else 'ENDED (no landing seen)'}"
                      f"  flight time {fmt(flight.elapsed(t))}")
    if t0 is None:
        sys.exit("empty recording")
    print(f"{flights} flight(s) in {fmt(t)}" + (", one still going at the end" if flight.running else ""))


if __name__ == "__main__":
    main()
