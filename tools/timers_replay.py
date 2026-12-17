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

from timers import LANDING_HOLD_S, TAKEOFF_HOLD_S, FlightTimer, fmt   # noqa: E402


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    flight, t0, t, flights, start = FlightTimer(), None, 0.0, 0, 0.0
    ship = landed = since = left = None
    with open(sys.argv[1], encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            t0 = row["t"] if t0 is None else t0
            t = row["t"] - t0
            v = (row["frame"].get("vehicle") or {}).get("state") or {}
            if not v and ship and left is None:
                left = t
            if v:
                now_landed = bool(((v.get("flight") or {}).get("state") or {}).get("is_landed"))
                name = v.get("class_name") or "?"
                if left is not None and t - left >= 30:
                    print(f"{fmt(left):>8}    out of the seat for {fmt(t - left)} (left it {'landed' if landed else 'not landed'}"
                          f"{', back in it ' + ('landed' if now_landed else 'not landed') if name == ship else ''})")
                left = None
                if name != ship:
                    print(f"{fmt(t):>8}  in {name} ({'landed' if now_landed else 'not landed'})")
                elif now_landed != landed and t - since < (LANDING_HOLD_S if landed else TAKEOFF_HOLD_S):
                    print(f"{fmt(t):>8}    short: {'landed' if landed else 'off the ground'} for {t - since:.1f} s")
                if name != ship or now_landed != landed:
                    ship, landed, since = name, now_landed, t
            event = flight.update(row["frame"], t)
            if event == "takeoff":
                start = t - flight.elapsed(t)
                print(f"{fmt(start):>8}  TAKE-OFF  {ship}")
            elif event:
                flights += 1
                print(f"{fmt(start + flight.elapsed(t)):>8}  {'LANDED' if event == 'landing' else 'ENDED (no landing seen)'}"
                      f"  flight time {fmt(flight.elapsed(t))}")
    if t0 is None:
        sys.exit("empty recording")
    if left is not None:
        print(f"{fmt(left):>8}    out of the seat until the end (left it {'landed' if landed else 'not landed'})")
    print(f"{flights} flight(s) in {fmt(t)}" + (", one still going at the end" if flight.flying else ""))


if __name__ == "__main__":
    main()
