# SC Telemetry Hub

<img src="assets/sc-telemetry-hub-icon-1024.png" alt="" width="96" align="right">

A local hub for Star Citizen's live telemetry. It reads what your ship and character are doing and turns it
into a cockpit around you: **voice callouts** on approach, **MFD screens** for real or home-built MFD panels,
live **Stream Deck** keys, and **force feedback** for your stick — each one optional, all from one app.

![Thrustmaster Cougar MFDs on a 12.5" display, next to a Stream Deck XL, during a landing](docs/images/hero.jpg)

> **Early fan project — free and open source (GPL-3.0-or-later), no warranty.** Expect rough edges; bugs
> and ideas go to [GitHub Issues](https://github.com/pinadesignjp/sc-telemetry/issues) (see
> [TESTING.md](TESTING.md) for what helps). Not affiliated with Cloud Imperium Games, Elgato, Thrustmaster,
> MOZA or WinWing.
>
> **Built with AI assistance.** The code was written with the help of Claude (Anthropic); design, decisions
> and testing on real hardware (Thrustmaster Cougar MFDs, Stream Deck XL, MOZA AB6, Star Citizen LIVE 4.x and 5.0)
> are the author's.

A jump point transit on the quantum travel page, Stanton to Pyro:

https://github.com/user-attachments/assets/57f97381-658c-4d04-a91f-2840682ade91

## What it does

| Module | What you get | You need |
|---|---|---|
| **Voice** | Height callouts on approach (500 … 10 m above the gear), **SINK RATE** and **CHECK GEAR** warnings — your own sounds if you like | nothing extra |
| **[Cockpit MFDs](#cockpit-mfds)** | Square MFD pages (flight, landing, quantum travel, ground under track, systems, IFCS, vitals) on any display, driven by real MFD buttons, a mouse or touch | Chrome or Edge; optionally MFD button units |
| **[Stream Deck](docs/stream-deck.md)** | Keys that show live values (altitude, V/S, gear, fuel, oxygen…) and press game actions; automatic flight / on foot / turret pages. **Frozen** (see [Stream Deck](#stream-deck)) | an Elgato Stream Deck, Stream Deck app 7.1+ |
| **[Force feedback](#force-feedback)** | Starts and stops a force feedback script for your stick together with the game | a MOZA base and an FFB script (e.g. SC-FFB) |

## How it works

```
                                          ┌─▶ voice: callouts and warnings
Star Citizen ──(local telemetry)──▶ hub ──┼─▶ cockpit MFD windows ──┐
                                          ├─▶ Stream Deck plugin ───┤
                                          └─▶ force feedback script │
                                    ◀────── MFD / deck key presses ─┘
```

- **The app** (`SC Telemetry.exe`) is the hub: it reads the game's telemetry once, works out height above
  the gear, flight mode and warnings, speaks the callouts, serves the MFD pages and the Stream Deck, and
  presses keyboard keys into Star Citizen when you press an MFD or deck button — **only while Star Citizen
  is the window in front**.
- Each module is optional. The app alone already gives you the voice callouts.
- Everything stays on your PC. Nothing is sent anywhere.

## What you need

- Windows 10 or 11
- Star Citizen **5.0 or later**, with Game Telemetry switched on and its passphrase in the app (install step 3)
- For the modules: see the table above

## Install

### 1. Get the package
Download the latest **SC-Telemetry-….zip** from this repo's **Releases** page and unzip it somewhere
permanent, e.g. `Documents\SC-Telemetry`. Inside: **`SC Telemetry.exe`**, the Stream Deck plugin and these
guides.

### 2. Open the app
Double-click **`SC Telemetry.exe`**.

![The SC Telemetry Hub app](docs/images/app.png)

Windows may warn about it because it isn't code-signed ("Windows protected your PC" → **More info → Run
anyway**). Some antivirus tools also flag freshly built Python programs; it's a false positive, but only run
builds from this repo's Releases. The app keeps its settings, log and recordings in `%APPDATA%\SC Telemetry`.

### 3. Switch on Star Citizen's telemetry and copy its passphrase (once)

1. In Star Citizen: **Options → Comms, FOIP, VR & Head Tracking → Game Telemetry: On**.
2. The same page shows the **Game Telemetry Passphrase**. Click it to copy it.
3. In the app: **Settings → Game passphrase → Paste**, then **Save**.

The passphrase is how the game knows the app is allowed to read its telemetry. It stays on your PC in the
app's settings and never goes into the log or a recording. If you press **Regenerate** in the game, paste the
new one again; the app tells you when the game refuses the old one.

The first time the app connects to a new game build, it reads the telemetry schema from your own
`StarCitizen.exe` (a few seconds). There's nothing else to download.

Coming from Star Citizen 4.x? The old **Settings → Enable telemetry** switch isn't needed on 5.0; you can
**Disable** it.

**Is Star Citizen installed somewhere else?** Set **Settings → Star Citizen folder** (the one that contains
`LIVE`). The app only needs it to read your keyboard rebinds. PTU players: **Channel → PTU**.

### 4. Set up the modules you want
- **Cockpit MFDs:** [Cockpit MFDs](#cockpit-mfds) below.
- **Stream Deck:** **Install plugin** in the app's Stream Deck row — details in
  [docs/stream-deck.md](docs/stream-deck.md).
- **Force feedback:** [Force feedback](#force-feedback) below.

### 5. Try it
Press **DEMO**: made-up flight data, everything should move. No keys are pressed in demo mode.
Then press **START** and start Star Citizen.

## Everyday use

1. Open **SC Telemetry** and press **START** — before or after starting Star Citizen, either works: the app
   waits for the game and connects as soon as you've spawned (and again after a restart).
2. Play. Leave the app open; minimising it is fine.
3. When you're done, press **STOP** or just close the app.

The status row tells you where things are: **BRIDGE** (running / demo / stopped), **GAME** (waiting / spawn in
/ live) and **FRAMES** per second. The line under the buttons says what to do next.

**Less clicking:** in Settings, tick **Start the bridge when the app opens**, and **Start the app with
Windows** if you like — it then opens minimised and ready when you sign in. In Cockpit windows → Setup, tick
**Open the cockpit windows with START / DEMO**.

**RECORD** starts the bridge with a recording, or starts/stops one while it runs — see
[TESTING.md](TESTING.md). **Recordings** and **Full log** open those folders/files.

## Voice

<img src="docs/images/sounds.png" alt="The Sounds list" width="300" align="right">

On an approach the hub calls out your height above the gear — 500, 400, 300, 200, 100, 50, 40, 30, 20 and
10 m — and warns **SINK RATE** (coming down fast, close to the ground) and **CHECK GEAR** (low and slow with
the gear up). It speaks once for every module, so two MFD windows never echo each other.

- **Mute / Unmute** in the app's Voice row, or the **CALLOUT** button on the flight MFD page.
- **Sounds** lists every callout: **Play**, **Replace…** with your own WAV (16-bit PCM, 0.1–10 s; silence at
  the start and end is trimmed) or **Reset** to the default.

## Cockpit MFDs

![Two Cougar MFDs on one 12.5" display: ground under track on the left, landing on the right](docs/images/mfd-pair-approach.jpg)

Square MFD pages for real MFD hardware or any spare display. Each MFD screen has a page set:

- **Flight:** **FLT** switches by itself between **LAND** (height above the gear, vertical speed, gear and
  VTOL, the SINK RATE / GEAR warnings), **ATMO** (altitude tape with ground clearance, flight path angle and
  turn rate, speed, G load, boost) and **SPACE** — or pin one with the bottom-row buttons. **IFCS** shows and
  toggles the flight assists. **QT** (quantum travel) comes up when you calibrate or jump: drive spool,
  calibration, destination, the jump countdown, then the drop and the drive's cooldown, with the nav computer
  working through each step.
  **Jump points:** at a gateway, QT goes to a calm **JUMP POINT** standby; when the wormhole pulls you in it
  plays the transit — aperture, corridor, breakout — with the time remaining estimated from your own past
  transits on that route. A transit that throws you out is logged as one.
- **Systems:** **PWR** (power systems), **WPN** (weapons, decoys, noise, gimbals), **ALRT** (the ship's
  warning lights), **BIO** (health, oxygen, food and water with time-to-low; comes up when you stand up) and
  **GND** (ground under track: what's under and behind you while you land — comes up on approach).
- **Pilot tools:** the bottom-right button of every systems page, **TOOLS**, opens a timer panel over the
  page: your **flight time** (starts on take-off, stops on landing) and a **stopwatch or countdown** — START /
  STOP, RESET, UP/DN, and TMR + / − for the countdown time (1 to 60 minutes). The countdown drains a bar, turns
  amber for its last 10 seconds and red once it's past zero; the **Timer at zero** sound (Sounds list) plays at
  zero once you give it a WAV. Closed, the TOOLS button shows the running time. Same timer as the Stream Deck's
  first stopwatch key.
- **Rockers / dials** in the corners of the unit: the bottom-left one (BRT on a Cougar) sets that screen's
  brightness, the bottom-right one (CON) the countdown time while the pilot tools are open. Cougars work as they
  are; other units are taught once in adjust mode (below).

<p>
<img src="docs/images/mfd-atmo.jpg" alt="The ATMO page: altitude tape, flight path angle, speed, G load and boost" width="58%">
<img src="docs/images/mfd-gnd.jpg" alt="The GND page: the ground profile behind the ship and TAIL CLEAR" width="32%">
</p>

<img src="docs/images/mfd-jump-point.gif" alt="The QT page through a jump point transit, Stanton to Pyro: standby at the gateway, aperture, corridor (sped up), breakout, transit complete" width="420">
<img src="docs/images/mfd-pilot-tools.png" alt="Pilot tools over the systems page: flight time 18:20 running, a 5-minute countdown at 3:12 with its bar draining" width="360">

The buttons around the screen are the MFD's own buttons (OSBs). Press them on a real MFD unit, or click / tap
them on screen.

### Setting up
Cockpit windows → **Setup**:

![Cockpit windows setup](docs/images/cockpit-windows.png)

1. **Add window…** — a name, the display it goes on (**Identify** shows each display's number), and what's on
   it: **two MFDs side by side** (systems + flight) or **one MFD** (flight or systems).
   **Rename…** gives a window any other name later.
2. **Adjust** opens the window on its display in adjust mode:

   ![Adjust mode on a 1920x720 display](docs/images/adjust-mode.png)

   - drag the squares onto your MFD bezels (arrow keys move by 1 pixel, Shift by 10; mouse wheel or + / −
     for size; **F** fits them all to the display again);
   - line them up: **Ctrl+arrow** snaps the selected square to that edge of the display (**Ctrl+Shift+arrow**
     all of them); **A** gives every square the selected one's size and height, side by side. Moving one
     square by hand leaves the others where they are;
   - fitted squares (not placed by hand) follow the display: **V** moves them to the middle, bottom or top,
     **H** spreads them out or keeps them together (centre, left, right), **PgUp / PgDn** sets their size;
   - **press any button on the MFD around each screen** to link that unit to it;
   - an MFD that isn't a Thrustmaster Cougar is taught once: press the button under the flashing ring,
     20 times, clockwise from the top-left, then its rockers / dials (below);
   - **R** teaches the rockers or dials in the corners (a Cougar's GAIN, SYM, BRT and CON work without it):
     up, then down, top-left, top-right, bottom-left, bottom-right; **S** skips a corner the unit doesn't have. The
     bottom-left one sets that screen's brightness, the bottom-right one the countdown in the pilot tools
     (OSB 11 on the left MFD). Dials that click work; dials that report as an axis don't;
   - **[ ]** and **, .** move the button labels to match your bezel;
   - **Enter** saves, **Esc** cancels.
3. **Open** (or START / DEMO with the tick box on) opens every window on its display.

What works where:

- **Thrustmaster Cougar MFDs over a screen** (what this was built on): one window with two MFDs on a wide
  display, e.g. a 1920×720 panel behind both bezels.
- **MFDs with their own screens** (WinWing, MOZA and similar): one window per MFD display. **Not tested on
  that hardware yet** — if you have it, please try [docs/testing-mfd-units.md](docs/testing-mfd-units.md)
  and report back. Units with more than 32 buttons (WinWing MFDs have 50): tick **Read MFD buttons
  directly** in Setup. Browsers only see a unit's first 32 buttons; with this on, the app reads the units
  itself. Nothing to install or remap.
- **Any spare monitor**: no MFD hardware needed; click the buttons with the mouse. **Adjust** places the MFDs
  anywhere on it (e.g. **V** for the bottom edge, **H** to keep them together).

The windows are Chrome or Edge in kiosk mode, each with its own browser profile (Setup → **Browser folder**).
MFD buttons are read while the game has focus. The layout lives in `%APPDATA%\SC Telemetry\cockpit-layout.json`.

## Force feedback

The app can start a force feedback script for a MOZA stick base whenever the game is connected, and stop it
again: Force feedback → **Setup** → the script's folder, script name, Python command and extra arguments, and
**Start force feedback with START**. Tick **End the script on STOP / quit and when the game closes** for
scripts that keep running on their own, such as **[SC-FFB](https://github.com/Subs-Curated-Bindings/SC-FFB)**
by Subliminal. MOZA Cockpit must be running for the base to produce force. The script is a separate project
with its own licence and setup; the hub only starts and stops it.

On Star Citizen 5.0 the script needs the game's passphrase too. The hub hands the one from its Settings to a
script it starts, in the environment as `SC_TELEMETRY_PASSPHRASE` (never on a command line), for scripts
that read it. Otherwise give the script the passphrase in its own settings (SC-FFB: `"passphrase"` in its
`settings.json`, or the passphrase field in the SC FFB app).

## Stream Deck

> **Frozen for now.** Cloud Imperium Games and Elgato now ship an official Star Citizen plugin and profiles
> for the Stream Deck. This plugin keeps working as it is but gets no new features for the time being. Using
> the official one instead? **Turn off** in the app's Stream Deck row, so the two don't compete.

![The SC Telemetry XL profile on a Stream Deck XL](docs/images/deck-xl.jpg)

Live keys for altitude, vertical speed, gear, lights, IFCS modes, fuel, oxygen, food and water and more, plus
an **Alerts** key that tells you when something needs attention, and automatic **flight / on foot / turret**
pages on the Stream Deck XL. Setting up keys, your own icons, pages, the Alerts key and the bundled XL profile:
**[docs/stream-deck.md](docs/stream-deck.md)**.

## Known limits (Star Citizen 5.0)

- Not in the telemetry: power levels (only on/off), pitch / roll, radar contacts, ammo, weapon heat, targets.
  Doors are one state for the whole ship. Pages and keys never fake data: missing values show "—".
- In the main menu and loading screens the game now keeps sending frames; the pages may show the last values
  there until you spawn (better menu handling is planned for a later version).
- Key presses go to Star Citizen only while it's the foreground window.
- Automatic Stream Deck page switching needs the bundled profile, so for now only on the Stream Deck XL.
- MFD units with their own screens are untested (see above).

## Updating

Download the new release zip, close the app, replace the folder, open the new `SC Telemetry.exe` and press
**Install plugin** again if you use a Stream Deck. Your settings, sounds, cockpit windows and Stream Deck keys
stay. **Always use the app and plugin from the same release.**

**From 0.7.x to 0.8 (Star Citizen 5.0):** 0.7 can't connect to 5.0. After updating, do
[install step 3](#3-switch-on-star-citizens-telemetry-and-copy-its-passphrase-once) once: Game Telemetry on in
the game, passphrase pasted in Settings. If you use force feedback, give your FFB script the passphrase too
(see [Force feedback](#force-feedback)).
If you used *Start the app with Windows* and moved the folder, untick and tick it again in Settings.

## Your data

Everything stays on your PC. The app reads the game's telemetry on your own machine (127.0.0.1) and passes it
only to your own cockpit windows, Stream Deck and force feedback script on the same PC. No accounts, no
analytics, nothing uploaded.

What it keeps, in `%APPDATA%\SC Telemetry`: its settings (including your game passphrase), a log (never the
passphrase), the game's list of actions, the schema cache, and recordings, only when you press **RECORD**.
Recordings leave out your character name and aUEC balance. Sharing one in a bug report is up to you. Delete
the folder to remove everything.

**Support and privacy questions:** [GitHub Issues](https://github.com/pinadesignjp/sc-telemetry/issues).

## Credits

- **Telemetry schema:** the hub reads Star Citizen's telemetry schema from your own copy of the game; Cloud
  Imperium Games documents the API at [https://developers.robertsspaceindustries.com/sc/sdk/5.0.0/](https://developers.robertsspaceindustries.com/sc/sdk/5.0.0/). Before that existed, SpartanWolf723's unofficial
  research ([SpartanWolf723/sc-telemetry-api](https://github.com/SpartanWolf723/sc-telemetry-api)) made this
  project possible — thank you.
- **Force feedback:** [SC-FFB](https://github.com/Subs-Curated-Bindings/SC-FFB) by Subliminal, which the
  hub can start for you.
- Star Citizen is a trademark of Cloud Imperium Games; Stream Deck is a trademark of Elgato; Thrustmaster
  and Cougar are trademarks of Guillemot Corporation; MOZA, WinWing and other hardware names belong to their
  owners. Game data and names belong to their owners. SC Telemetry Hub is an independent project, not
  endorsed or supported by Roberts Space Industries or Cloud Imperium Games. It follows CIG's developer terms
  for tools that connect to the game ([https://developers.robertsspaceindustries.com/sc/sdk/5.0.0/](https://developers.robertsspaceindustries.com/sc/sdk/5.0.0/)).

## Licence

**SC Telemetry Hub by pinadesign** is free software under the **GNU General Public License, version 3 or any
later version** (GPL-3.0-or-later) — see [LICENSE](LICENSE). You may use, share, change and even sell it, as
long as you pass on the source under the same licence and keep the attribution: the additional terms in
LICENSE ask modified versions to keep "SC Telemetry Hub by pinadesign" with a link to
[pinadesign.jp](https://pinadesign.jp) in their Info screen and README, to mark themselves as modified, and
not to use the pinadesign name.

Not covered by the GPL (details in [NOTICE.md](NOTICE.md)): the voice clips, the photos (© pinadesign, all rights reserved — the screenshots are
CC BY 4.0), the icon artwork and the pinadesign name. Bundled third-party software keeps its own licences:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), with the full texts in the release zip.
Releases up to v0.6.0 were MIT licensed and stay so.

**Contributing:** contributions are welcome under the same licence. By sending one you also allow
pinadesign to use it in pinadesign's own products under other terms.

## Running from source (developers)

- **App and hub:** Python 3.10+ with tkinter (the python.org installer has it). `pip install -r
  bridge\requirements.txt`, then `py bridge\app.py` for the app. The hub also runs on its own without a
  window: `py bridge\bridge.py --help` (`--fake`, `--dry-run`, `--record FILE`, `--replay FILE`, `--sc-dir`,
  `--channel PTU`, `--no-voice`…). It serves the MFD pages at `http://127.0.0.1:8765/mfd/` (`?window=<name>`,
  `&adjust=1`). The `.bat` files in the repo still work for that; the release zip doesn't include them.
- **MFD pages:** `mfd\mfd-live.html` (one file, no build step); the cockpit layout format is described in
  `bridge\bridge.py` (`DEFAULT_LAYOUT`, `clean_screen`), the windows in `bridge\cockpit.py`.
- **Plugin:** Node.js 24. In `streamdeck\`: `npm ci`, then `npm run pack` → `streamdeck\dist\*.streamDeckPlugin`.
  The plugin is a thin client; key faces and logic live in `bridge\faces.py` and `bridge\deck.py`
  (protocol notes at the top of `deck.py`).
- **Images** for this README live in `docs/images/` and are copied into the release zip.
- **Releases:** push a tag `vX.Y.Z` — GitHub Actions builds `SC Telemetry.exe` (and runs its self-test) and
  the plugin on Windows and attaches the release zip to a Release. *Run workflow* on the Actions tab builds
  the same zip without releasing.
- **Telemetry schema:** not in the repo. `bridge\schema.py` reads it from the running game's
  `StarCitizen.exe` (else the one in the Settings channel's folder) when the hub connects, and caches it per
  game build in `%APPDATA%\SC Telemetry\schema`. `py bridge\schema.py <StarCitizen.exe> [out.fds]` lists
  what a game build carries; `bridge.py --schema out.fds` uses a saved descriptor set instead of the game.
