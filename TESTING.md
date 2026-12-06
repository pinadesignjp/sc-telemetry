# Testing guide

Thanks for testing! This is an early build: the most useful thing you can do is **play normally** with the
deck next to you and tell us what was wrong, missing or hard to read.

## First run checklist

1. `enable-telemetry.bat`, then restart the RSI Launcher completely.
2. Install the plugin, import the starter layout (or set up a few keys yourself).
3. Put **one key on Shows: Alerts** — it tells you what's going on when other keys are dark.
4. `bridge\start-bridge-demo.bat` first: the keys should move with made-up flight data. Close it.
5. `bridge\start-bridge.bat`, start Star Citizen, spawn in. The Alerts key should go
   BRIDGE OFFLINE → NO GAME → SPAWN IN → quiet.

## Things worth trying

- Flying: take-off, landing, low and fast, space. Do altitude, V/S, speed and gear look right?
- Toggles: lights, gear, VTOL, cruise, coupled — press them on the deck and in the game; does the key follow?
- Custom keys: something you use a lot (ATC, helmet, …).
- On foot / EVA: oxygen, health, food & water.
- Other ships, other seats (co-pilot, turret) — what shows, what goes dark?
- A key or style you wish existed.

## Recording a session (very helpful)

Instead of `start-bridge.bat`, run **`bridge\record-session.bat`**. Play as usual; the telemetry is saved to
`bridge\recordings\session-<date>-<time>.jsonl`. We can replay it exactly as it happened, which turns
"the altitude key flickered at some point" into a fix.

- Your aUEC balance is **not** saved. The file does contain ship names and in-game entity ids.
- Files get big (a few MB per 10 minutes) — **zip them** before sending; they shrink a lot.
- Note roughly *when* something odd happened ("about 12 minutes in, landing at Lorville").

## Reporting

Open a GitHub **Issue** in this repo (or message the author) with:

- **Versions:** the bridge window prints `SC telemetry bridge X.Y.Z` at the top; plugin version is in
  Stream Deck app → Preferences → Plugins.
- **What you did, what you expected, what happened.** A phone photo of the deck says a lot.
- **The bridge window text** around the problem (select + copy, or a screenshot).
- **Your keyboard layout** if a key press did the wrong thing (US, JP, DE, FR…).
- A recording, if you have one.

## Known issues

- The starter layout's second GEAR key (row 1, column 7) is an unconfigured key — set it to something useful.
- Plugin icons are placeholders.
