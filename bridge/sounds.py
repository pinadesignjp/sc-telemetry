"""Your own voice files: replacing, checking and resetting the callout / warning sounds.

Each sound is a slot ("500", "sink-rate", "callouts-on", ...). The player looks for <slot>.wav first in your
folder (%APPDATA%\\SC Telemetry\\sounds) and then in the defaults (mfd\\callouts next to the bridge). Replacing a
sound copies your file into your folder, so nothing points at a file that might move later; Reset deletes your
copy and the default plays again.

Files are checked when you pick them, not when they're due in flight: a plain PCM WAV, 16-bit, mono or stereo,
0.1-10 s (what Windows' built-in player plays reliably). Silence at the start and end is trimmed (a quiet
lead-in makes a callout feel late); loudness is left as it is.
"""
import array
import os
import sys
import wave

import callouts

TRIM_LEVEL = 184          # about -45 dBFS on 16-bit samples: quieter than this counts as silence
KEEP_LEAD_S = 0.005       # keep this much before the first sound
KEEP_TAIL_S = 0.05        # and this much after the last
MIN_S, MAX_S = 0.1, 10.0

LABELS = {"sink-rate": "Sink rate", "check-gear": "Check gear", callouts.CALLOUTS_ON: "Callouts on",
          callouts.TIMER_DONE: "Timer at zero"}


def label(slot):
    return LABELS.get(slot) or (f"{slot} m" if slot.isdigit() else slot)


def user_dir(data_dir):
    path = os.path.join(data_dir, "sounds")
    os.makedirs(path, exist_ok=True)
    return path


def resolve(slot, folders):
    """(path, index of the folder it came from) for the first folder that has <slot>.wav, or (None, None)."""
    for i, folder in enumerate(folders):
        path = os.path.join(folder, f"{slot}.wav")
        if os.path.isfile(path):
            return path, i
    return None, None


def check_wav(path):
    """Read a WAV the way the player needs it. Returns (params, frames bytes) or raises ValueError (readable)."""
    if not path.lower().endswith(".wav"):
        raise ValueError("needs a WAV file - export or convert it to WAV first (e.g. with Audacity)")
    try:
        with wave.open(path, "rb") as w:
            params = w.getparams()
            frames = w.readframes(w.getnframes())
    except (OSError, EOFError, wave.Error) as e:
        raise ValueError(f"not a plain PCM WAV ({e}) - export it as 16-bit PCM WAV") from None
    if params.comptype != "NONE":
        raise ValueError("compressed WAV - export it as uncompressed 16-bit PCM WAV")
    if params.sampwidth != 2:
        raise ValueError(f"{params.sampwidth * 8}-bit WAV - export it as 16-bit PCM WAV")
    if params.nchannels not in (1, 2):
        raise ValueError(f"{params.nchannels} channels - use mono or stereo")
    secs = params.nframes / float(params.framerate)
    if not MIN_S <= secs <= MAX_S:
        raise ValueError(f"{secs:.1f} s long - callouts need {MIN_S}-{MAX_S:.0f} s")
    return params, frames


def trim(params, frames):
    """Cut silence at the start and end (16-bit samples). Returns the frames to keep."""
    a = array.array("h")
    a.frombytes(frames)
    if sys.byteorder == "big":                       # WAV samples are little-endian
        a.byteswap()
    ch = params.nchannels
    loud = [i // ch for i, v in enumerate(a) if abs(v) > TRIM_LEVEL]
    if not loud:
        return frames                                # all quiet: leave it, the length check already passed
    first = max(0, loud[0] - int(KEEP_LEAD_S * params.framerate))
    last = min(len(a) // ch, loud[-1] + 1 + int(KEEP_TAIL_S * params.framerate))
    width = 2 * ch
    return frames[first * width:last * width]


def replace(slot, src, data_dir):
    """Check src, trim it and copy it into your folder as <slot>.wav. Returns (seconds before, seconds after)."""
    params, frames = check_wav(src)
    kept = trim(params, frames)
    dest = os.path.join(user_dir(data_dir), f"{slot}.wav")
    tmp = dest + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(params.nchannels)
        w.setsampwidth(2)
        w.setframerate(params.framerate)
        w.writeframes(kept)
    os.replace(tmp, dest)
    width = 2 * params.nchannels
    return len(frames) / width / params.framerate, len(kept) / width / params.framerate


def reset(slot, data_dir):
    """Delete your copy of a slot (the default plays again). True if there was one."""
    path = os.path.join(user_dir(data_dir), f"{slot}.wav")
    if os.path.isfile(path):
        os.remove(path)
        return True
    return False
