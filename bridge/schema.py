"""Star Citizen's telemetry schema, read out of the player's own StarCitizen.exe.

The hub ships none of CIG's files: the game already carries the protobuf descriptors of its telemetry
service (sc/game/telemetry/v1/*.proto), so the hub reads them from the installed exe, read-only, and keeps
a copy per game build in its data folder (schema\\telemetry-<size>-<time>.fds). A new patch = a new exe =
read once more (about a second for the 100+ MB file). The schema therefore always matches the game that
is installed, which is what CIG asks of apps: each game release has its own API.

How the descriptors are found: each one is a serialized FileDescriptorProto, which starts with field 1
(the file name): 0x0A <length> "sc/game/telemetry/v1/<x>.proto". From there the fields are walked while
they look like FileDescriptorProto fields in ascending order; the first byte that can't be one ends it.
Then it must parse, carry the same name and the sc.game.telemetry package. (Same idea as SC-FFB's schema
reader, written separately.)

    py schema.py "C:\\...\\StarCitizen\\PTU\\Bin64\\StarCitizen.exe" [out.fds]
lists what it finds (and writes the descriptor set if asked), for checking a new game build.
"""
import os
import re
import sys

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

PACKAGE = "sc.game.telemetry.v1"
SERVICE = PACKAGE + ".GameTelemetryService"
NAME_RE = re.compile(rb"\x0a([\x01-\x7f])(sc/game/telemetry/v1/[A-Za-z0-9_]{1,64}\.proto)")
# FileDescriptorProto field number -> wire type (2 = length-delimited, 0 = varint); 10/11 may also be packed
FIELDS = {1: (2,), 2: (2,), 3: (2,), 4: (2,), 5: (2,), 6: (2,), 7: (2,), 8: (2,), 9: (2,), 10: (0, 2), 11: (0, 2),
          12: (2,), 14: (0,), 15: (2,)}
CACHE_PREFIX = "telemetry-"


def _varint(b, i):
    v = shift = 0
    while i < len(b) and shift < 64:
        byte = b[i]
        i += 1
        v |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return v, i
        shift += 7
    return None, i


def _walk(data, start, limit=1 << 20):
    """End offset of the FileDescriptorProto that starts at `start` (field 1, the name)."""
    i, end, last = start, start, 0
    stop = min(len(data), start + limit)
    while i < stop:
        tag, j = _varint(data, i)
        if tag is None:
            break
        field, wire = tag >> 3, tag & 7
        if field not in FIELDS or wire not in FIELDS[field] or field < last or (field == 1 and last):
            break                                    # not a field of this message, or out of order: it ended
        if wire == 2:
            n, j = _varint(data, j)
            if n is None or j + n > stop:
                break
            j += n
        else:
            v, j = _varint(data, j)
            if v is None:
                break
        i, end, last = j, j, field
    return end


def extract(data):
    """{proto file name: serialized FileDescriptorProto} for every telemetry descriptor found in `data`."""
    found = {}
    for m in NAME_RE.finditer(data):
        name = m.group(2).decode("ascii")
        if m.group(1)[0] != len(m.group(2)):
            continue                                 # the length byte doesn't fit the name: just a string
        blob = data[m.start():_walk(data, m.start())]
        try:
            fd = descriptor_pb2.FileDescriptorProto.FromString(blob)
        except Exception:
            continue
        if fd.name != name or fd.package != PACKAGE or not (fd.message_type or fd.service or fd.enum_type):
            continue
        if len(blob) > len(found.get(name, b"")):    # several copies: keep the most complete
            found[name] = blob
    return found


def descriptor_set(found):
    """A FileDescriptorSet with dependencies before the files that import them."""
    files = {n: descriptor_pb2.FileDescriptorProto.FromString(b) for n, b in found.items()}
    out, done = descriptor_pb2.FileDescriptorSet(), set()

    def add(n, seen=()):
        if n in done or n not in files or n in seen:
            return
        for dep in files[n].dependency:
            add(dep, seen + (n,))
        out.file.add().CopyFrom(files[n])
        done.add(n)

    for n in sorted(files):
        add(n)
    return out


class Schema:
    """The game's message classes by short name (schema.TelemetryStreamRequest), plus a gRPC stub."""

    def __init__(self, fds_bytes, source=""):
        self.source = source
        self.fds = descriptor_pb2.FileDescriptorSet.FromString(fds_bytes)
        self.pool = descriptor_pool.DescriptorPool()
        for f in self.fds.file:
            self.pool.Add(f)
        self.files = [f.name for f in self.fds.file]
        self._classes = {}
        try:
            self.service = self.pool.FindServiceByName(SERVICE)
        except KeyError:
            self.service = None

    def __getattr__(self, name):                     # schema.TelemetryStreamResponse etc.; missing = AttributeError
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._classes:
            try:
                desc = self.pool.FindMessageTypeByName(f"{PACKAGE}.{name}")
            except KeyError:
                raise AttributeError(name) from None
            self._classes[name] = message_factory.GetMessageClass(desc)
        return self._classes[name]

    @property
    def has_stream(self):
        return hasattr(self, "TelemetryStreamResponse")

    def methods(self):
        return [m.name for m in self.service.methods] if self.service else []

    def stub(self, channel):
        return _Stub(self, channel)


class _Stub:
    """GameTelemetryService over any grpc (or grpc.aio) channel, built from the game's own descriptors."""

    def __init__(self, schema, channel):
        path = "/" + SERVICE + "/"
        ser = lambda m: m.SerializeToString()
        if schema.service:
            for m in schema.service.methods:
                out = schema.__getattr__(m.output_type.name)
                make = channel.unary_stream if m.server_streaming else channel.unary_unary
                setattr(self, m.name, make(path + m.name, request_serializer=ser, response_deserializer=out.FromString))
        elif schema.has_stream:                      # no service descriptor: the stream alone, request is empty
            self.TelemetryStream = channel.unary_stream(path + "TelemetryStream", request_serializer=lambda _: b"",
                                                        response_deserializer=schema.TelemetryStreamResponse.FromString)


def game_exe(sc_dir, channel):
    return os.path.join(sc_dir, channel, "Bin64", "StarCitizen.exe")


def load(exe, cache_dir, log=print):
    """The Schema for this exe: from the cache, or read out of the exe once. None (with a reason logged) if not."""
    try:
        st = os.stat(exe)
    except OSError:
        log(f"telemetry schema: no game at {exe}")
        return None
    key = f"{CACHE_PREFIX}{st.st_size}-{int(st.st_mtime)}.fds"
    cached = os.path.join(cache_dir, key)
    if os.path.isfile(cached):
        try:
            with open(cached, "rb") as f:
                s = Schema(f.read(), source=exe)
            if s.has_stream:
                return s
        except Exception:
            pass                                     # damaged cache: read the exe again
    try:
        with open(exe, "rb") as f:
            data = f.read()
    except OSError as e:
        log(f"telemetry schema: can't read {exe} ({e})")
        return None
    found = extract(data)
    del data
    if not found:
        log(f"telemetry schema: none found in {exe} - a game build this hub doesn't understand yet")
        return None
    blob = descriptor_set(found).SerializeToString()
    try:
        s = Schema(blob, source=exe)
    except Exception as e:
        log(f"telemetry schema: found {', '.join(sorted(found))} in {exe} but couldn't use it ({e})")
        return None
    if not s.has_stream:
        log(f"telemetry schema: {exe} has {', '.join(sorted(found))} but no telemetry frame type")
        return None
    try:
        os.makedirs(cache_dir, exist_ok=True)
        olds = sorted((os.path.join(cache_dir, n) for n in os.listdir(cache_dir) if n.startswith(CACHE_PREFIX)),
                      key=os.path.getmtime)
        for p in olds[:-3]:                          # LIVE + PTU + one spare: drop older builds
            os.remove(p)
        with open(cached, "wb") as f:
            f.write(blob)
    except OSError as e:
        log(f"telemetry schema: couldn't cache it ({e}) - fine, read again next time")
    log(f"telemetry schema read from {exe}: {', '.join(s.files)}; calls: {', '.join(s.methods()) or 'stream only'}")
    return s


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    with open(sys.argv[1], "rb") as fh:
        raw = fh.read()
    hits = extract(raw)
    print(f"{len(hits)} telemetry schema file(s) in {sys.argv[1]}:")
    for n, b in sorted(hits.items()):
        fd = descriptor_pb2.FileDescriptorProto.FromString(b)
        print(f"  {n}: {len(b)} bytes, {len(fd.message_type)} messages, {len(fd.enum_type)} enums, "
              f"{len(fd.service)} services, imports {list(fd.dependency) or 'nothing'}")
    if hits:
        sch = Schema(descriptor_set(hits).SerializeToString())
        print(f"frame type: {'yes' if sch.has_stream else 'NO'}; calls: {', '.join(sch.methods()) or 'none'}")
    if len(sys.argv) > 2 and hits:
        with open(sys.argv[2], "wb") as fh:
            fh.write(descriptor_set(hits).SerializeToString())
        print(f"descriptor set written to {sys.argv[2]}")
