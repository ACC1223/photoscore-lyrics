from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from struct import pack, unpack_from


SCORE_SIGNATURE = b"Neuratron PhotoScore\0"
BACKUP_PREFIX = b"Backup\0"
MANUSCRIPT_PREFIX = b"Manscrpt\0"
BACKUP_PREAMBLE_SIZE = 13
LYRIC_OPCODE = 0x0f


@dataclass(frozen=True)
class NativeScoreHeader:
    file_kind: str
    version: int
    body_offset: int
    body_size: int
    page_extent_internal: tuple[int, int]


@dataclass(frozen=True)
class NativeScoreTrack:
    name: str
    abbreviation: str
    length_offset: int
    event_start: int
    event_end: int


@dataclass(frozen=True)
class NativeScoreEvent:
    offset: int
    data: bytes

    @property
    def opcode(self) -> int:
        return self.data[0]

    @property
    def notehead_count(self) -> int:
        return self.opcode >> 3 if self.opcode & 7 == 4 else 0


@dataclass(frozen=True)
class NativeLyric:
    text: str
    vertical_offset: int
    horizontal_offset: int


def _encode_displacement(value: int) -> int:
    if not -127 <= value <= 127:
        raise ValueError("Native lyric displacements must be between -127 and 127")
    return 128 - value if value < 0 else value


def _decode_displacement(value: int) -> int:
    return 128 - value if value & 128 else value


def encode_opt_lyric(lyric: NativeLyric) -> bytes:
    """Encode one record. The caller determines its placement in the staff stream."""
    encoded = lyric.text.encode("utf-16-le")
    if (not encoded or len(encoded) > 510
            or any(ord(character) < 32 or 127 <= ord(character) <= 159 for character in lyric.text)):
        raise ValueError("A native lyric requires 1–255 UTF-16 units of printable text")
    return pack("<BHBB", LYRIC_OPCODE, len(encoded) + 2,
                _encode_displacement(lyric.vertical_offset),
                _encode_displacement(lyric.horizontal_offset)) + encoded


def decode_opt_lyric(event: NativeScoreEvent) -> NativeLyric:
    data = event.data
    if len(data) < 7 or event.opcode != LYRIC_OPCODE:
        raise ValueError(f"Expected a native lyric record at {event.offset:#x}")
    size, vertical, horizontal = unpack_from("<HBB", data, 1)
    if size != len(data) - 3 or size % 2 or size > 512:
        raise ValueError(f"Invalid native lyric length at {event.offset:#x}")
    return NativeLyric(data[5:].decode("utf-16-le"),
                       _decode_displacement(vertical), _decode_displacement(horizontal))


def _inspect_header(head: bytes, size: int) -> NativeScoreHeader:
    kind, prefix_size = "score", 0
    if head.startswith(BACKUP_PREFIX):
        kind, prefix_size = "backup", len(BACKUP_PREFIX)
    elif head.startswith(MANUSCRIPT_PREFIX):
        kind, prefix_size = "manuscript", len(MANUSCRIPT_PREFIX)
    version_offset = prefix_size + len(SCORE_SIGNATURE)
    if head[prefix_size:version_offset] != SCORE_SIGNATURE:
        raise ValueError("Missing PhotoScore native score signature")
    if version_offset >= len(head):
        raise ValueError("Truncated PhotoScore version byte")
    version = head[version_offset]
    if version != 5:
        raise ValueError(f"PhotoScore native version {version} has not been verified")
    body_offset = version_offset + 1 + (BACKUP_PREAMBLE_SIZE if kind == "backup" else 0)
    if len(head) < body_offset + 4:
        raise ValueError("Truncated PhotoScore page extent")
    width, height = unpack_from("<HH", head, body_offset)
    return NativeScoreHeader(kind, version, body_offset, size - body_offset, (2 * width, 2 * height))


def inspect_opt(path: Path) -> NativeScoreHeader:
    with path.open("rb") as source:
        head = source.read(len(MANUSCRIPT_PREFIX) + len(SCORE_SIGNATURE) + 1 + BACKUP_PREAMBLE_SIZE + 4)
        size = source.seek(0, 2)
    return _inspect_header(head, size)


def _read_wstring(data: bytes, start: int) -> tuple[str, int]:
    end = start
    while end + 2 <= len(data):
        if data[end:end + 2] == b"\x00\x00":
            return data[start:end].decode("utf-16-le"), end + 2
        end += 2
    raise ValueError(f"Unterminated native staff name at {start:#x}")


def read_opt_tracks(data: bytes) -> tuple[NativeScoreTrack, ...]:
    """Locate the staff streams read by PhotoScore 8 at 0x4ce050."""
    header = _inspect_header(data, len(data))
    count_offset = header.body_offset + 7
    if count_offset >= len(data):
        raise ValueError("Truncated native staff count")
    count = data[count_offset]
    if count >= 64:
        raise ValueError(f"Invalid native staff count {count}")
    tracks = []
    position = count_offset + 1
    for _ in range(count):
        name, after_name = _read_wstring(data, position + 3)
        abbreviation, length_offset = _read_wstring(data, after_name)
        event_start = length_offset + 4
        if event_start > len(data):
            raise ValueError(f"Truncated native staff length at {length_offset:#x}")
        event_end = event_start + unpack_from("<I", data, length_offset)[0]
        if event_end > len(data):
            raise ValueError(f"Truncated native staff stream at {event_start:#x}")
        tracks.append(NativeScoreTrack(name, abbreviation, length_offset, event_start, event_end))
        position = event_end
    return tuple(tracks)


def iter_opt_events(data: bytes, track: NativeScoreTrack) -> Iterator[NativeScoreEvent]:
    """Walk a PhotoScore v5 stream by the original record sizes at 0x5e0770."""
    if not 0 <= track.event_start <= track.event_end <= len(data):
        raise ValueError("Invalid native staff stream range")
    position = track.event_start
    while position < track.event_end:
        opcode = data[position]
        match opcode & 7:
            case 0 | 2:
                size = 1
            case 1 | 3 | 5:
                size = 2
            case 4:
                size = 5 + (opcode >> 3)
            case 6:
                size = 5 if opcode & 0x7f else 3
            case 7:
                if position + 3 > track.event_end:
                    raise ValueError(f"Truncated native event length at {position:#x}")
                size = 3 + unpack_from("<H", data, position + 1)[0]
        end = position + size
        if end > track.event_end:
            raise ValueError(f"Truncated native event at {position:#x}")
        yield NativeScoreEvent(position, data[position:end])
        position = end
