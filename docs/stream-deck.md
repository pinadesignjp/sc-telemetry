# Stream Deck

The SC Telemetry plugin adds live keys to the Elgato Stream Deck app. Back to the [main README](../README.md).

## Install

In the app's **Stream Deck** row: **Install plugin** (or double-click the `.streamDeckPlugin` file). The
Stream Deck app asks to install it; you'll find **SC Telemetry** in its action list: **SC Key**, **SC Icon**
and **SC Auto Page**. Without the app running, the keys stay dark — one key set to **Shows: Alerts** tells
you why.

**Stream Deck XL:** during the install, Stream Deck also asks whether to add the **SC Telemetry XL**
profile — **say yes**. Automatic page switching only works in that profile. Missed the prompt? Uninstall the
plugin and install it again to get it back. (Double-clicking a `.streamDeckProfile` file doesn't do the same
thing: that makes your own copy, which the plugin isn't allowed to switch.)

![The SC Telemetry XL profile on a Stream Deck XL](images/deck-xl.jpg)

## Setting up keys

Drag **SC Key** onto a key, click it, and use the settings panel at the bottom of the Stream Deck app:

![Settings panel for a custom-keys button](images/key-settings.png)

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

## Timers

The timers run in the app, so every deck and screen shows the same time:

- **Shows: Stopwatch 1 / 2 / 3** — three separate stopwatches. Set **Tap** to *Stopwatch start / stop* and **Hold**
  to *Stopwatch reset* (both under **Timers** in the list). Tap starts and stops it; holding the key for 0.8 s stops it and sets it to zero. Green =
  running, white = stopped. Tap and Hold act on the stopwatch the key shows, so for another one just copy the key and
  change **Shows**; keys showing the same one always match. Name it with **Label** (COMBAT, MINING...).
  They work without the game, too, and keep running through STOP and START.
- **Countdown** — a stopwatch key's **Style** can also be *Count down from* 1 to 60 minutes. Tap starts and pauses it, hold
  puts it back to the full time. Amber = the last 10 seconds; at zero the app says so, the key turns red and counts how
  far over you are. The voice is the *Timer at zero* sound in the app's **Sounds** list (silent until it has a WAV) and
  follows the callouts' Mute.
- **Shows: Flight time** — starts by itself on take-off and stops at touchdown; the last flight's time stays until the
  next take-off. Short hops off the ground (under 10 s) and bounces don't count. While you're out of the seat the time
  holds (white); sit back down in the same ship, still in the air, and it carries on with the time away included.
  Sat down in a ship that's already flying, or started the app in mid-air? It counts from then.

A new key comes with *Landing gear* as its Tap action — **change Tap before you press it**, or it will move the gear.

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

<img src="images/alert-bridge-offline.png" alt="Alerts key showing BRIDGE OFFLINE" width="100" align="right">

Telemetry keys go dark when there's nothing to show. One key set to **Shows: Alerts** tells you why,
and anything else that needs attention — one message at a time, most important first:

| Alerts key | Meaning / what to do |
|---|---|
| **BRIDGE OFFLINE** | The app isn't running, or is stopped → open SC Telemetry and press START |
| **UPDATE BRIDGE** | Plugin is newer than the app → use the app and plugin from the same release |
| **NO GAME** | App running, game not answering → SC not started, or telemetry not switched on ([install step 3](../README.md#3-switch-on-star-citizens-telemetry-once), and restart the launcher) |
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
QT FUEL shows "— —" when the ship has no quantum drive or the game doesn't send quantum fuel.

## Updating

**Edited the SC Telemetry XL profile?** Export a copy from the Stream Deck app before updating, in case a
plugin update brings back the original. **Coming from 0.5 on an XL:** the old one-page starter you imported is
a normal profile of yours — keep it or delete it. Auto paging uses the new **SC Telemetry XL** profile.
