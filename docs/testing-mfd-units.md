# Testing MFDs with their own screens (WinWing, MOZA and others)

For testers with MFD units that have their own displays (for example WinWing or MOZA F-18-style MFDs). The hub has only been tested with Thrustmaster Cougar MFDs over a separate screen, so everything below is unverified on your hardware. Nothing here presses keys in the game: use DEMO.

## Before you start
- SC Telemetry Hub running, DEMO pressed (made-up flight data, no game needed).
- Each MFD's screen set up as a normal Windows display (Windows Settings → System → Display shows it).
- Chrome or Edge installed.
- **Units with more than 32 buttons (WinWing MFDs: 50):** Cockpit windows → **Setup** → tick **Read MFD buttons directly**. The browser only sees the first 32 buttons of a unit; with this on, the app reads the units itself. Nothing to install or remap. Check the app's log after DEMO: one line per unit, `direct MFD buttons: <name> (Vendor: xxxx Product: xxxx), 50 buttons (slot 100)`.

## 1. Does the browser see the unit?
1. Open a Gamepad API tester page in Chrome (for example https://hardwaretester.com/gamepad).
2. Press a button on each MFD.
- **Send back:** the name / id shown for each unit (e.g. "… (Vendor: xxxx Product: xxxx)"), the number of buttons it reports, and whether **two of your units show the same id**.
- With **Read MFD buttons directly** on, the tester page still shows the browser's view (32 at most); the app's log lines above show what the app reads. Send both.

## 2. One window per MFD
1. In the hub: Cockpit windows → **Setup** → **Add window…**: a name (e.g. `left`), the MFD's display, "One MFD: systems". Add a second one (e.g. `right`, the other MFD's display, "One MFD: flight").
2. **Open** on the Cockpit windows row (or tick "Open the cockpit windows with START / DEMO" and press DEMO).
- **Send back:** did each window open full screen on the right MFD display? Any window on the wrong screen, or not opening (the row says why)?

## 3. Adjust: place the screen, link the unit, teach the buttons
1. Setup → **Adjust** on one window. Click the window once (keyboard focus).
2. Drag / arrow keys / mouse wheel until the square sits in the visible area of the MFD; the rings show where the button labels will land. `[ ]` changes the spacing of the 5 buttons on each side, `, .` moves them in / out from the edge.
3. Press any button on **that** MFD: it's linked. Because it isn't a Cougar, teaching starts: press the button under the **flashing ring**, 20 times, clockwise from the top-left. The unit line on the screen ends in **direct** (the app reads it) or **browser**.
4. Then the **rockers / dials** in the corners: up, then down, top-left, top-right, bottom-left, bottom-right (the flashing square shows which). **S** (or Space) skips a corner your unit doesn't have; **R** teaches them again later on their own (also on Cougars). To try them: the bottom-left one dims / brightens that screen; on the left MFD, OSB 11 opens the pilot tools and the bottom-right one sets the countdown.
5. **Enter** saves (Esc cancels).
6. Same for the other window.
- If you change **Read MFD buttons directly** after linking two units **with the same id**, link them again here (their slot numbers change).
- **Send back:** did linking and all 20 presses work? Did any button not register, or register twice? Which corners does your unit have rockers or dials in, do they click (one press per step) or turn smoothly, and did each up / down register? Could the rings be lined up with the real buttons? The final values shown on the screen (size, OSB inset, spread): they can become the defaults for your model.

## 4. Use it
1. Press the top-row buttons on each MFD: the page should change on **that** MFD only.
2. Click a window that isn't the panel, then press MFD buttons again (input while the panel isn't focused).
3. Unplug and replug one MFD, then press its buttons.
- **Send back:** anything that reacted on the wrong MFD, didn't react while unfocused, or stopped working after replugging (especially with two identical units).

## Where things are (for reports)
- Layout: `%APPDATA%\SC Telemetry\cockpit-layout.json` (please attach it).
- Log: the app's **Full log** button.
- Browser profiles: Setup → **Browser folder** (safe to delete while the windows are closed).
