# Testing and reporting problems

This is an early build: the most useful thing you can do is **play normally** with the deck and MFDs next
to you and report what was wrong, missing or hard to read.

**Have MFDs with their own screens (WinWing, MOZA or similar)?** They're untested — please go through
[docs/testing-mfd-units.md](docs/testing-mfd-units.md).

## First run checklist

1. Open `SC Telemetry.exe`. In Star Citizen: **Options → Comms, FOIP, VR & Head Tracking → Game Telemetry: On**,
   click the passphrase to copy it, then in the app **Settings → Game passphrase → Paste → Save**.
2. **Install plugin**. On a Stream Deck XL, say **yes** when Stream Deck offers the **SC Telemetry XL** profile.
3. Put **one key on Shows: Alerts** — it tells you what's going on when other keys are dark.
4. **DEMO** first: the keys should move with made-up flight data.
5. **START**, start Star Citizen, spawn in. The Alerts key should go
   BRIDGE OFFLINE → NO GAME → SPAWN IN → quiet, and the app's GAME light WAITING → SPAWN IN → LIVE.

## Things worth trying

- Flying: take-off, landing, low and fast, space. Do altitude, V/S, speed and gear look right?
- Toggles: lights, gear, VTOL, cruise, coupled — press them on the deck and in the game; does the key follow?
- Custom keys: something you use a lot (ATC, helmet, …).
- On foot / EVA: oxygen, health, food & water.
- Other ships, other seats (co-pilot, turret, remote turret) — what shows, what goes dark?
- Auto paging (XL): sit down, stand up, take a turret seat — does the deck follow? Wrong page anywhere?
- Voice: approach and land — do the height callouts match? Any SINK RATE / CHECK GEAR when there shouldn't be?
- Cockpit MFDs: do the pages switch by themselves at the right moments (LAND on approach, GND, BIO on foot)?
- A key or style you wish existed.

## Recording a session (very helpful)

Press **RECORD** instead of START (or press it while the app runs). Play as usual; press **REC ● STOP**
when you're done. The **Recordings** button opens the folder (`%APPDATA%\SC Telemetry\recordings`, files
named `session-<date>-<time>.jsonl`). We can replay a recording exactly as it happened, which turns
"the altitude key flickered at some point" into a fix.

- Your aUEC balance is **not** saved. The file does contain ship names and in-game entity ids.
- Files get big (a few MB per 10 minutes) — **zip them** before sending; they shrink a lot.
- Note roughly *when* something odd happened ("about 12 minutes in, landing at Lorville").

## Reporting

Open a [GitHub Issue](https://github.com/pinadesignjp/sc-telemetry/issues) with:

- **Versions:** the app shows its version top right; plugin version is in Stream Deck app → Preferences → Plugins.
- **Cockpit windows:** `%APPDATA%\SC Telemetry\cockpit-layout.json` if the problem is about the MFD screens.
- **What you did, what you expected, what happened.** A phone photo of the deck says a lot.
- **The log** around the problem: **Full log** in the app opens `app.log` (copy the part around the problem).
- **Your keyboard layout** if a key press did the wrong thing (US, JP, DE, FR…).
- A recording, if you have one.

## Known issues

- Plugin icons are placeholders.
