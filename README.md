# SC Telemetry

Live Star Citizen telemetry on an Elgato Stream Deck. Keys show your ship and character state
(altitude, vertical speed, gear, lights, IFCS modes, fuel, oxygen, food & water…) and can press
game actions, with a single **Alerts** key that tells you when something needs attention.

![SC Telemetry on a Stream Deck XL during a flight](docs/images/deck.jpg)

> **Early fan project — free and open source (MIT), no warranty.** Expect rough edges; bugs and ideas go
> to [GitHub Issues](https://github.com/pinadesignjp/sc-telemetry/issues) (see [TESTING.md](TESTING.md) for
> what helps). Not affiliated with Cloud Imperium Games or Elgato.
>
> **Built with AI assistance.** The code was written with the help of Claude (Anthropic); design,
> decisions and testing on real hardware (Stream Deck XL, Star Citizen LIVE 4.x) are the author's.

## How it works

```
Star Citizen ──(local telemetry, 127.0.0.1:2942)──▶ SC Telemetry bridge ──▶ Stream Deck plugin ──▶ your keys
                                                          ▲                                       │
                                                          └──────── key presses ◀──────────────────┘
```

- **The app** (`SC Telemetry.exe`) runs the bridge: it reads the game's telemetry, decides what every key
  shows and presses keyboard keys into Star Citizen when you press a deck key — **only while Star
  Citizen is the window in front**.
- **The plugin** adds one action to the Stream Deck app: **SC Key**. Every key on the deck is an SC Key
  with its own settings. Without the app running, the keys stay dark.
- Everything stays on your PC. Nothing is sent anywhere.

## What you need

- Windows 10 or 11
- An Elgato Stream Deck (the bundled profile is for the **XL**, 32 keys; the plugin works on any model)
- **Stream Deck app 7.1 or newer**
- Star Citizen **LIVE 4.x**, with telemetry switched on (step 3)

## Install

### 1. Get the package
Download the latest **SC-Telemetry-….zip** from this repo's **Releases** page and unzip it somewhere
permanent, e.g. `Documents\SC-Telemetry`. Inside: **`SC Telemetry.exe`**, the Stream Deck plugin (with
the SC Telemetry XL profile inside it) and these guides.

### 2. Open the app
Double-click **`SC Telemetry.exe`**.

![The SC Telemetry app](docs/images/app.png)

Windows may warn about it because it isn't code-signed ("Windows protected your PC" → **More info → Run
anyway**). Some antivirus tools also flag freshly built Python programs; it's a false positive, but only run
builds from this repo's Releases. The app keeps its settings, log and recordings in `%APPDATA%\SC Telemetry`.

### 3. Switch on Star Citizen's telemetry (once)
In the app: **Settings → Enable telemetry**. It sets one Windows setting for your user
(`GRPC_CLIENT_SERVER_ENABLED=true`); nothing else changes. Then **quit the RSI Launcher completely** —
including the tray icon — and start it again. A launcher that was already open doesn't see the change.
**Disable** in the same place undoes it.

**Is Star Citizen installed somewhere else?** Set **Settings → Star Citizen folder** (the one that contains
`LIVE`). The app only needs it to read your keyboard rebinds. PTU players: **Channel → PTU**.

### 4. Install the plugin
In the app's **Stream Deck** row: **Install plugin** (or double-click the `.streamDeckPlugin` file). The
Stream Deck app asks to install it; you'll find **SC Telemetry → SC Key** in its action list.

**Stream Deck XL:** during the install, Stream Deck also asks whether to add the **SC Telemetry XL**
profile — **say yes**. Automatic page switching only works in that profile. Missed the prompt? Uninstall the
plugin and install it again to get it back. (Double-clicking a `.streamDeckProfile` file doesn't do the same
thing: that makes your own copy, which the plugin isn't allowed to switch.)

### 5. Try it
Press **DEMO**: made-up flight data, the keys should move. No keys are pressed in demo mode.
Then press **START** and start Star Citizen.

## Everyday use

1. Open **SC Telemetry** and press **START** — before or after starting Star Citizen, either works: the app
   waits for the game and connects as soon as you've spawned (and again after a restart).
2. Play. Leave the app open; minimising it is fine.
3. When you're done, press **STOP** or just close the app.

The status row tells you where things are: **BRIDGE** (running / demo / stopped), **GAME** (waiting / spawn in
/ live) and **FRAMES** per second. The line under the buttons says what to do next.

**Less clicking:** in Settings, tick **Start the bridge when the app opens**, and **Start the app with
Windows** if you like — it then opens minimised and ready when you sign in. A desktop shortcut works too:
right-click `SC Telemetry.exe` → *Show more options* → *Send to* → *Desktop (create shortcut)*.

**RECORD** starts the bridge with a recording, or starts/stops one while it runs — see
[TESTING.md](TESTING.md). **Recordings** and **Full log** open those folders/files.

## Setting up keys

Drag **SC Key** onto a key, click it, and use the settings panel at the bottom of the Stream Deck app:

![Settings panel for a custom-keys button](docs/images/key-settings.png)

| Setting | What it does |
|---|---|
| **Shows** | What the key displays: altitude, V/S, gear, lights, fuel, oxygen, outside temperature, gravity… or *Nothing (plain button)*, or *Alerts*. Click it to search, or pick a category |
| **Style** | How it's drawn: big number, number + bar, both states, annunciator, arrow… (depends on what it shows) |
| **Label** | Your own text instead of the default label. On a plain button, `A\|B` gives two lines |
| **Tap** | Game action on a short press (search by name or category), **Custom keys…** for any key combo, or **Type a game action name…** |
| **Hold** | Game action when held ≥ 0.45 s. With no hold action, tap fires the moment you press |
| **Hint** | The small line at the bottom. Blank = automatic ("tap", "tap · hold"); a single space hides it |

Copy / paste keys in the Stream Deck app to make variations quickly — settings come along.

**Shows and Tap are separate.** A CRUISE key shows cruise control state; it only toggles cruise once you
pick a Tap action for it. Matching actions for the common toggles:

| Shows | Tap | SC default key |
|---|---|---|
| Cruise control | ifcs throttle swap mode | LAlt+C |
| Lights | lights | L |
| Coupled / decoupled | ifcs vector decoupling toggle | C |
| Landing gear | toggle landing system | N |
| VTOL | vtol toggle | K |
| Gimbals | weapon gimbals state toggle | G |
| Power (all / engines / shields / weapons) | power toggle / … thrusters / … shields / … weapons | U / I / O / P |
| ESP, G-safe, prox assist, speed limiter, gravity comp, stability | the matching *ifcs …* action | **none — give it a key in SC first** |

**Shows**, **Tap** and **Hold** open a searchable list: type part of a name (`gear`, `power`, `decoy`) or click a
category to narrow it down. Each action shows its key in your SC setup on the right.

Actions shown in **orange** in the Tap list have no keyboard key in your SC setup; pressing them
gives **NOT BOUND**. Bind them in Star Citizen's keybinding options, then STOP and START the app.

**Custom keys** — for anything not in the list (contact ATC, helmet, cargo…): choose *Custom keys…*,
type the combo as SC's keybind files name keys (`lalt+n`, `rctrl+f5`, `np_1`…; modifiers are
`lalt ralt lctrl rctrl lshift rshift`), and choose *tap* or a long press. The box turns red until the combo
is valid. Custom keys are literal: if you rebind that action in SC later, update the key too.

**Type a game action name…** saves an action by its SC name (e.g. `v_lights`). Today the bridge can only press
actions it knows a key for; once Star Citizen 5.0's telemetry lets tools trigger game actions directly, this
is where any action the game offers will work.

The bridge uses your keyboard rebinds from SC's `actionmaps.xml`, so named actions follow your binds.
Keys are sent as physical key positions — on non-US keyboard layouts, symbol keys may not match their
printed labels (letters, digits and F-keys are fine).

## Your own icons: SC Icon

Drag **SC Icon** onto a key to show **your own two images** instead of a drawn face — e.g. a gear-up and a
gear-down picture. Set the images in the Stream Deck app's image box above the settings (**state 1** = off,
**state 2** = on); your own PNGs and icon packs both work. Then choose how it switches:

- **with a game value** — pick any on/off value (landing gear, lights, cruise, decoupled, a power system…).
  The key shows state 2 while it's on; tick *swap* for the opposite. Without game data it keeps its last state.
  For gear and VTOL you also choose what happens **while it moves**: keep the icon until it arrives, or show
  where it's going — plus optional **text on it** (e.g. `MOVING`). The text uses the key's own title style
  (font, size, colour, position — the T menu) and only shows when the key's title is empty.
- **on each press** — for things the game doesn't report, like the helmet. The icon flips every time the
  tap action goes through. If it ever gets out of step, **hold** the key: that flips the icon without
  pressing anything in game.

Tap and Hold work exactly as on SC Key. Prefer live text (amber while moving, green when down)? That's
**SC Key** with *Shows: Landing gear*.

## Pages: flight, on foot, turret

The plugin comes with an **SC Telemetry XL** profile with three pages — **flight**, **on foot** and
**turret**. Installing the plugin adds it to your profiles (say yes when asked) without switching to it;
pick it in the Stream Deck app's profile list.

- **By hand:** the page keys in the profile (Stream Deck's own *Go to Page* / *Next Page* actions) work any time.
- **Automatically:** the **SC Auto Page** key shows where you are (FLIGHT / ON FOOT / TURRET) and flips the
  page when that changes — sit down as pilot, stand up or go EVA, take a turret seat. A page you pick by hand
  stays until your situation changes again. Tap the key to turn auto paging on or off; its settings say which
  page belongs to which situation.
- Auto paging only works in the **SC Telemetry XL** profile that came with the plugin (Stream Deck only lets a
  plugin switch its own profiles) and only on a deck where an Auto Page key is showing — so keep one on every
  page. On a different profile (Discord, OBS…) nothing ever pulls you back.
- **Other Stream Deck models** (MK.2, Mini, Neo, +, Studio…): all keys work, but there's no bundled
  layout yet, so no auto paging. The Auto Page key still shows where you are, with **MANUAL** at the bottom;
  switch pages with Stream Deck's own page keys. **A three-page layout for your model is very welcome** —
  export it from the Stream Deck app and open an issue, and it can ship with the plugin so auto paging works
  on your deck too.
- **DEMO** mode walks through all three situations every two minutes (a landing as pilot, 30 s on foot,
  30 s in a turret), so you can watch it switch without the game.

## The Alerts key

<img src="docs/images/alert-bridge-offline.png" alt="Alerts key showing BRIDGE OFFLINE" width="100" align="right">

Telemetry keys go dark when there's nothing to show. One key set to **Shows: Alerts** tells you why,
and anything else that needs attention — one message at a time, most important first:

| Alerts key | Meaning / what to do |
|---|---|
| **BRIDGE OFFLINE** | The app isn't running, or is stopped → open SC Telemetry and press START |
| **UPDATE BRIDGE** | Plugin is newer than the app → use the app and plugin from the same release |
| **NO GAME** | App running, game not answering → SC not started, or telemetry not switched on (step 3, and restart the launcher) |
| **SPAWN IN** | Game connected; telemetry only starts once you're spawned |
| **SC NOT IN FRONT** | A key press was refused because Star Citizen wasn't the active window (click into the game) |
| **NOT BOUND** | That action has no keyboard key in SC → bind it in SC, or use Custom keys |
| **BAD KEYS** | A custom key combo the bridge can't read |
| **TEST MODE** | DEMO (or replay) mode: presses are only logged |
| **SINK RATE** | Descending fast close to the ground |
| **LOW OXYGEN / LOW HEALTH / LOW FUEL** | Below 25 % (oxygen, health) or 10 % (hydrogen) |

The pressed key itself flashes white when the press went through, red when it didn't.

## The SC Telemetry XL profile

Installed with the plugin (Stream Deck XL). It's a starting point: change, add and move keys as you like.
The bottom row is the same on every page: **ALERTS** on the left, then **AUTO PAGE** and the page keys
(**TURRET · GND · FLT**).

**Page 1 — FLIGHT**

| | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| **1** | ALT | HEADING | G | STAB ⚑ | COUPLED | NAV/SCM | GEAR | GEAR |
| **2** | V/S arrow | V/S | SPEED | G-COMP ⚑ | SPD LIM ⚑ | · | VTOL | LIGHTS |
| **3** | QT FUEL | HYDROGEN | BOOST | · | CRUISE | · | HELMET ✎ | ATC ✎ |

**Page 2 — ON FOOT:** outside temperature, breathable air, pressure, oxygen, body temperature, health,
heart rate, food + water, HELMET ✎.
**Page 3 — TURRET:** light amplification — plenty of room for your own turret keys.

⚑ unbound in SC by default — bind it in SC or the key reports NOT BOUND.
✎ custom keys (`lalt+h`, `lalt+n`) from the author's own setup — check your binds and edit the key.
QT FUEL shows "— —" on LIVE 4.x: the game doesn't send quantum fuel there yet.

## Credits

- **Telemetry schema:** `bridge/proto/sc_telemetry_v1.proto` comes from SpartanWolf723's unofficial research
  into Star Citizen's gRPC telemetry: [SpartanWolf723/sc-telemetry-api](https://github.com/SpartanWolf723/sc-telemetry-api).
  This project wouldn't exist without it — thank you.
- Star Citizen is a trademark of Cloud Imperium Games; Stream Deck is a trademark of Elgato. Game data and
  names belong to their owners. Cloud Imperium Games hasn't published rules for the telemetry yet; if they
  object to tools like this one, it comes down.

## Licence

The code is **MIT** licensed — see [LICENSE](LICENSE). Not covered by it (details in [NOTICE.md](NOTICE.md)): the telemetry schema in
`bridge/proto/` (SpartanWolf723's work, see Credits), the photo `docs/images/deck.jpg` (© pinadesign, all
rights reserved — the other screenshots are CC BY 4.0) and the pinadesign name. Bundled third-party software
keeps its own licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), with the full texts in the release zip.
Voice clips are not covered by the MIT licence; see NOTICE.md.

## Known limits (LIVE 4.x)

- No quantum spool / jump state, no quantum fuel, no salvage/mining/turret modes, no helmet state in the
  telemetry. Keys never fake data: missing values show "— —".
- Key presses go to Star Citizen only while it's the foreground window.
- Automatic page switching needs the bundled profile, so for now only on the Stream Deck XL (see
  [Pages](#pages-flight-on-foot-turret)).

## Updating

Download the new release zip, close the app, replace the folder, open the new `SC Telemetry.exe` and press
**Install plugin** again. Your keys and their settings stay — they live in the Stream Deck app — and so do
the app's settings. **Always use the app and plugin from the same release.**
If you used *Start the app with Windows* and moved the folder, untick and tick it again in Settings.
- **Edited the SC Telemetry XL profile?** Export a copy from the Stream Deck app before updating, in case a
  plugin update brings back the original.
- **Coming from 0.5 on an XL:** the old one-page starter you imported is a normal profile of yours — keep it or
  delete it. Auto paging uses the new **SC Telemetry XL** profile.

## Running from source (developers)

- **App and bridge:** Python 3.10+ with tkinter (the python.org installer has it). `pip install -r
  bridge\requirements.txt`, then `py bridge\app.py` for the app. The bridge also runs on its own without a
  window: `py bridge\bridge.py --help` (`--fake`, `--dry-run`, `--record FILE`, `--replay FILE`, `--sc-dir`,
  `--channel PTU`…). The `.bat` files in the repo (`bridge\start-bridge.bat`, `start-bridge-demo.bat`,
  `record-session.bat`, `enable-telemetry.bat`, `disable-telemetry.bat`) still work for that; the release zip
  doesn't include them.
- **Plugin:** Node.js 24. In `streamdeck\`: `npm ci`, then `npm run pack` → `streamdeck\dist\*.streamDeckPlugin`.
  The plugin is a thin client; key faces and logic live in `bridge\faces.py` and `bridge\deck.py`
  (protocol notes at the top of `deck.py`).
- **Images** for this README live in `docs/images/` and are copied into the release zip.
- **Releases:** push a tag `vX.Y.Z` — GitHub Actions builds `SC Telemetry.exe` (and runs its self-test) and the plugin on Windows and attaches
  the release zip to a Release. *Run workflow* on the Actions tab builds the same zip without releasing.
- `bridge\proto\` holds the telemetry schema (from [SpartanWolf723/sc-telemetry-api](https://github.com/SpartanWolf723/sc-telemetry-api), see Credits) and the Python files
  generated from it; they need `protobuf >= 7.35.1` and `grpcio >= 1.85.4`.
