"""Sound player for callouts and warnings: one sound at a time, by slot name.

Slots are names ("500", "sink-rate", "check-gear", later anything else); each maps to one WAV file named
<slot>.wav, looked up in a list of folders (your own sounds first, then the defaults). Adding a sound for a new event = a new slot name + a file, nothing else.

Rules (the same as the MFD panel had):
  - One sound at a time; a new sound cuts the old one off (newest wins) ...
  - ... except that a callout never cuts off a warning (callouts.is_warning).
  - Muted: nothing plays, except a test sound (the sound check on unmute).

Windows plays through winsound (built in, plain PCM WAV only, default output device). Elsewhere the player
only logs what it would play, so the logic can be tested anywhere. Whether a sound is still playing is worked
out from the WAV's length, since winsound can't be asked.
"""
import os
import sys
import time
import wave

from callouts import is_warning

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    import winsound


def wav_seconds(path):
    """Length of a WAV file in seconds, or None if it isn't a readable plain PCM WAV."""
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (OSError, EOFError, wave.Error):
        return None


class Player:
    def __init__(self, folders, slots, log=print, clock=time.monotonic):
        self.folders = [folders] if isinstance(folders, str) else list(folders)
        self.log = log
        self.clock = clock
        self.muted = False
        self.files = {}                  # slot -> (path, seconds), only slots with a playable WAV
        self.source = {}                 # slot -> index of the folder it came from (0 = first)
        for slot in slots:
            for i, folder in enumerate(self.folders):
                path = os.path.join(folder, f"{slot}.wav")
                if not os.path.isfile(path):
                    continue
                secs = wav_seconds(path)
                if secs is None:
                    log(f"sound {slot}: {path} is not a plain PCM WAV - skipped")
                    continue
                self.files[slot], self.source[slot] = (path, secs), i
                break
        self._said = None                # slot playing now (or last played)
        self._until = 0.0                # when it ends

    def available(self):
        return set(self.files)

    def busy(self):
        return self._said is not None and self.clock() < self._until

    def play(self, slot, test=False):
        """Play a slot. Returns True if it started."""
        if slot not in self.files or (self.muted and not test):
            return False
        if self.busy() and is_warning(self._said) and not is_warning(slot):
            return False                 # a warning is never cut off by a callout
        path, secs = self.files[slot]
        self._said, self._until = slot, self.clock() + secs
        if IS_WINDOWS:
            try:
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            except RuntimeError as e:    # no output device, bad file...
                self.log(f"sound {slot}: couldn't play ({e})")
                return False
        else:
            self.log(f"sound {slot} (not on Windows: not played)")
        return True

    def stop(self):
        if IS_WINDOWS:
            winsound.PlaySound(None, 0)
        self._said, self._until = None, 0.0
