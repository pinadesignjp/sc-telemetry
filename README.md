# SC Telemetry Deck

Live Star Citizen telemetry on an Elgato Stream Deck. Keys show your ship and character state
(altitude, vertical speed, gear, lights, IFCS modes, fuel, oxygen, food & water…) and can press
game actions, with a single **Alerts** key that tells you when something needs attention.

![The starter layout on a Stream Deck XL during a flight](docs/images/deck.jpg)

> **Early test build — private, for friends.** Expect rough edges and please report them
> (see [TESTING.md](TESTING.md)). Not affiliated with Cloud Imperium Games or Elgato.
>
> **Built with AI assistance.** The code was written with the help of Claude (Anthropic); design,
> decisions and testing on real hardware (Stream Deck XL, Star Citizen LIVE 4.x) are the author's.

## How it works

```
Star Citizen ──(local telemetry, 127.0.0.1:2942)──▶ SC Telemetry bridge ──▶ Stream Deck plugin ──▶ your keys
                                                          ▲                                       │
                                                          └──────── key presses ◀──────────────────┘
```

- **The bridge** (`SC-Bridge.exe`, or `bridge.py`) reads the game's telemetry, decides what every key
  shows and presses keyboard keys into Star Citizen when you press a deck key — **only while Star
  Citizen is the window in front**.
- **The plugin** adds one action to the Stream Deck app: **SC Key**. Every key on the deck is an SC Key
  with its own settings. Without the bridge running, the keys stay dark.
- Everything stays on your PC. Nothing is sent anywhere.

## What you need

- Windows 10 or 11
- An Elgato Stream Deck (the starter layout is for the **XL**, 32 keys; the plugin works on any model)
- **Stream Deck app 7.1 or newer**
- Star Citizen **LIVE 4.x**, with telemetry switched on (step 2)

## Install

### 1. Get the package
Download the latest **SC-Telemetry-Deck-….zip** from this repo's **Releases** page and unzip it
somewhere permanent, e.g. `Documents\SC-Telemetry-Deck`.

### 2. Switch on Star Citizen's telemetry (once)
Double-click **`enable-telemetry.bat`**. It sets one Windows setting for your user
(`GRPC_CLIENT_SERVER_ENABLED=true`). Then **quit the RSI Launcher completely** — including the tray icon —
and start it again. A launcher that was already open doesn't see the change.
(`disable-telemetry.bat` undoes it.)

### 3. Install the plugin
Double-click **`com.pinadesign.sctelemetry.streamDeckPlugin`**. The Stream Deck app installs it; you'll find
**SC Telemetry → SC Key** in its action list. To check the version: Stream Deck app → Preferences → Plugins.

### 4. Import the starter layout (optional)
Double-click **`profiles\PD SC Streamdeck XL.streamDeckProfile`** and accept the import. It's a
starting point — see [the layout](#the-starter-layout) below.

### 5. Run the bridge
Double-click **`bridge\start-bridge.bat`** and keep its window open while you play (closing it stops the
bridge). Then start Star Citizen and spawn in.

Windows may warn about `SC-Bridge.exe` (it didn't on our test PC) because it isn't code-signed ("Windows protected your PC" →
**More info → Run anyway**). Some antivirus tools also flag freshly built Python programs; it's a false
positive, but only run builds from this repo's Releases.

**Is SC installed somewhere else?** Open `start-bridge.bat` in Notepad and change `SC_DIR` to your Star
Citizen folder (the one that contains `LIVE`). The bridge only needs it to read your keyboard rebinds.

**Try it without the game:** `bridge\start-bridge-demo.bat` plays made-up flight data so you can see
the keys move. No keys are pressed in demo mode.

## Everyday use

Until the planned SC Telemetry app arrives, the routine is:

1. Double-click **`bridge\start-bridge.bat`** — before or after starting Star Citizen, either works: the
   bridge waits for the game and connects as soon as you've spawned (and again after a restart).
2. Play. Leave the bridge window open; minimising it is fine.
3. When you're done, close the bridge window.

**Desktop shortcut:** right-click `start-bridge.bat` → *Show more options* → *Send to* → *Desktop (create
shortcut)*. To have it start minimised: right-click the new shortcut → *Properties* → *Run:* **Minimized**.
Optional: rename it to "SC Telemetry Deck".

## Setting up keys

Drag **SC Key** onto a key, click it, and use the settings panel at the bottom of the Stream Deck app:

![Settings panel for a custom-keys button](docs/images/key-settings.png)

| Setting | What it does |
|---|---|
| **Shows** | What the key displays: altitude, V/S, gear, lights, fuel, oxygen… or *Nothing (plain button)*, or *Alerts* |
| **Style** | How it's drawn: big number, number + bar, both states, annunciator, arrow… (depends on what it shows) |
| **Label** | Your own text instead of the default label. On a plain button, `A\|B` gives two lines |
| **Tap** | Game action on a short press, or **Custom keys…** for any key combo |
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

Actions shown in **orange** in the Tap list have no keyboard key in your SC setup; pressing them
gives **NOT BOUND**. Bind them in Star Citizen's keybinding options, then restart the bridge.

**Custom keys** — for anything not in the list (contact ATC, helmet, cargo…): choose *Custom keys…*,
type the combo as SC's keybind files name keys (`lalt+n`, `rctrl+f5`, `np_1`…; modifiers are
`lalt ralt lctrl rctrl lshift rshift`), and choose *tap* or a long press. The box turns red until the combo
is valid. Custom keys are literal: if you rebind that action in SC later, update the key too.

The bridge uses your keyboard rebinds from SC's `actionmaps.xml`, so named actions follow your binds.
Keys are sent as physical key positions — on non-US keyboard layouts, symbol keys may not match their
printed labels (letters, digits and F-keys are fine).

## The Alerts key

<img src="docs/images/alert-bridge-offline.png" alt="Alerts key showing BRIDGE OFFLINE" width="100" align="right">

Telemetry keys go dark when there's nothing to show. One key set to **Shows: Alerts** tells you why,
and anything else that needs attention — one message at a time, most important first:

| Alerts key | Meaning / what to do |
|---|---|
| **BRIDGE OFFLINE** | The bridge isn't running → start `start-bridge.bat` |
| **UPDATE BRIDGE** | Plugin is newer than the bridge → use the bridge from the same release |
| **NO GAME** | Bridge running, game not answering → SC not started, or telemetry not switched on (step 2, and restart the launcher) |
| **SPAWN IN** | Game connected; telemetry only starts once you're spawned |
| **SC NOT IN FRONT** | A key press was refused because Star Citizen wasn't the active window (click into the game) |
| **NOT BOUND** | That action has no keyboard key in SC → bind it in SC, or use Custom keys |
| **BAD KEYS** | A custom key combo the bridge can't read |
| **DRY RUN** | Demo/replay mode: presses are only logged |
| **SINK RATE** | Descending fast close to the ground |
| **LOW OXYGEN / LOW HEALTH / LOW FUEL** | Below 25 % (oxygen, health) or 10 % (hydrogen) |

The pressed key itself flashes white when the press went through, red when it didn't.

## The starter layout

`profiles\PD SC Streamdeck XL.streamDeckProfile` (XL, one page):

![The starter layout in the Stream Deck app](docs/images/starter-layout.png)

| | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| **1** | ALT | HEADING | G | G-COMP ⚑ | COUPLED | NAV/SCM | GEAR | GEAR |
| **2** | V/S arrow | V/S | SPEED | CRUISE | SPD LIM ⚑ | · | VTOL | LIGHTS |
| **3** | QT FUEL | HYDROGEN | BOOST | · | · | · | · | · |
| **4** | ALERTS | · | HEALTH | HEART | FOOD + WATER | · | HELMET ✎ | ATC ✎ |

⚑ unbound in SC by default — bind it in SC or the key reports NOT BOUND.
✎ custom keys (`lalt+h`, `lalt+n`) from the author's own setup — check your binds and edit the key.
QT FUEL shows "— —" on LIVE 4.x: the game doesn't send quantum fuel there yet.

## Known limits (LIVE 4.x)

- No quantum spool / jump state, no quantum fuel, no salvage/mining/turret modes, no helmet state in the
  telemetry. Keys never fake data: missing values show "— —".
- Key presses go to Star Citizen only while it's the foreground window.
- One Stream Deck profile page; automatic page switching (on foot / flying / turret) is planned.

## Updating

Download the new release zip, close the bridge window, replace the folder, double-click the new
`.streamDeckPlugin`. Your keys and their settings stay — they live in the Stream Deck app.
**Always use the bridge and plugin from the same release.**

## Running from source (developers)

- **Bridge:** Python 3.10+. `bridge\start-bridge.bat` sets up `bridge\.venv` from `requirements.txt` on first
  run when there's no `SC-Bridge.exe` next to it. Options: `python bridge.py --help`
  (`--fake`, `--dry-run`, `--record FILE`, `--replay FILE`, `--sc-dir`, `--channel PTU`…).
- **Plugin:** Node.js 24. In `streamdeck\`: `npm ci`, then `npm run pack` → `streamdeck\dist\*.streamDeckPlugin`.
  The plugin is a thin client; key faces and logic live in `bridge\faces.py` and `bridge\deck.py`
  (protocol notes at the top of `deck.py`).
- **Images** for this README live in `docs/images/` and are copied into the release zip.
- **Releases:** push a tag `vX.Y.Z` — GitHub Actions builds `SC-Bridge.exe` and the plugin on Windows and attaches
  the tester zip to a Release. *Run workflow* on the Actions tab builds the same zip without releasing.
- `bridge\proto\` holds the telemetry schema (recovered from the game client by the community) and the Python files
  generated from it; they need `protobuf >= 7.35.1` and `grpcio >= 1.85.4`.
