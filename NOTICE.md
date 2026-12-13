# Licences and what they cover

The code in this repository is licensed under the **GNU General Public License, version 3 or (at your
option) any later version** (GPL-3.0-or-later), with additional terms under section 7 — keep the
"SC Telemetry Hub by pinadesign" attribution, mark modified versions, no rights to the pinadesign name.
The licence text and the additional terms are in [LICENSE](LICENSE).

Releases up to and including v0.6.0 were published under the MIT License and stay available under it.

These parts are **not** covered by the GPL:

- **Telemetry schema.** bridge/proto/sc_telemetry_v1.proto is from SpartanWolf723's unofficial
  research (https://github.com/SpartanWolf723/sc-telemetry-api) and remains his work; the Python files
  generated from it (bridge/proto/*_pb2*.py) are derived from it. They are included with credit and are
  not covered by this project's licence.

- **Images in docs/images/:**
  - the screenshots (app.png, key-settings.png, alert-bridge-offline.png, cockpit-windows.png,
    adjust-mode.png, sounds.png, settings.png) are licensed under Creative Commons Attribution 4.0
    (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/), credit "pinadesign";
  - the photos (deck.jpg, hero.jpg, mfd-pair-approach.jpg, mfd-atmo.jpg, mfd-gnd.jpg, deck-xl.jpg) are
    (c) 2026 pinadesign, all rights reserved. They show the author's own designs: the PD Link Stream Deck
    holder and encoder unit, and the 3D-printed cover that mounts the Thrustmaster Cougar MFDs on a
    12.5" display. The Cougar MFDs, the Stream Deck, the display and any other commercial hardware shown
    belong to their makers and are not licensed by anything in this repository.

- **App icon artwork** (assets/, bridge/icon.png, bridge/app.ico) is (c) 2026 pinadesign. It may be
  used unchanged to identify this program; modified versions should use their own icon.

- **The name "pinadesign"** is not licensed. Forks and modified versions should use their own name (see
  the additional terms in LICENSE).

- **Third-party software** bundled in the release builds keeps its own licence; see
  THIRD_PARTY_NOTICES.md.

- **Trademarks.** Star Citizen is a trademark of Cloud Imperium Games; Stream Deck is a trademark of
  Elgato; Thrustmaster and Cougar are trademarks of Guillemot Corporation; MOZA, WinWing and other
  hardware names belong to their owners. Game imagery belongs to Cloud Imperium Games. This project is
  not affiliated with any of them.

## Audio assets

The GPL covers the source code only. It does not cover the voice clips (`*.wav` callouts and warnings).

The voice clips were generated with ElevenLabs text-to-speech (elevenlabs.io). They may be used and
redistributed as part of this software. They may not be extracted for use elsewhere, sold, or
redistributed separately.
