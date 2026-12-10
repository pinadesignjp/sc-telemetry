# What the MIT licence doesn't cover

The code in this repository is MIT licensed (see [LICENSE](LICENSE)). These parts are not:

- bridge/proto/sc_telemetry_v1.proto is from SpartanWolf723's unofficial
  research (https://github.com/SpartanWolf723/sc-telemetry-api) and remains
  his work; the Python files generated from it (bridge/proto/*_pb2*.py) are
  derived from it. They are included with credit and are not covered by
  the MIT licence.

- Images in docs/images/:
  - screenshots (app.png, key-settings.png, alert-bridge-offline.png) are
    licensed under Creative Commons Attribution 4.0
    (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/),
    credit "pinadesign";
  - the photo deck.jpg is (c) 2026 pinadesign, all rights reserved. The
    hardware shown in it, apart from the Stream Deck itself, is the author's
    own design and is not licensed by anything in this repository.

- The name "pinadesign" is not licensed. Forks and modified versions should
  use their own name.

- Third-party software bundled in the release builds keeps its own licence;
  see THIRD_PARTY_NOTICES.md.

- Star Citizen is a trademark of Cloud Imperium Games; Stream Deck is a
  trademark of Elgato. This project is not affiliated with either.

## Audio assets

The MIT License covers the source code only. It does not cover the voice clips
(`*.wav` callouts and warnings).

The voice clips were generated with ElevenLabs text-to-speech (elevenlabs.io).
They may be used and redistributed as part of this software. They may not be
extracted for use elsewhere, sold, or redistributed separately.