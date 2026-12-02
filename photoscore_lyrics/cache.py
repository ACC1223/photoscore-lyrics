from dataclasses import dataclass
from pathlib import Path
from struct import unpack_from

from PIL import Image, ImageDraw, ImageOps


INDEX_MAGIC = bytes.fromhex("fe ff ff 0f")
INDEX_RECORD_SIZES = {4: 815, 5: 819}
SCAN_MAGIC = b"Compressed\0"
SCAN_HEADER_SIZE = 60
MAX_SCAN_BYTES = 32 * 1024 * 1024
STAFF_RECORD_SIZES = {0: 44, 2: 48, 3: 56}
STAFF_FOOTER_SIZES = {0: 4, 2: 24, 3: 24, 6: 24}
V6_STAFF_RECORD_SIZES = {1: 2120, 5: 10312}


class FormatError(ValueError):
    """A cache record is incomplete or uses an unverified layout."""


@dataclass(frozen=True)
class Staff:
    left: int
    top: int
    right: int
    bottom: int
    lines: int


@dataclass(frozen=True)
class Page:
    slot: int
    page_id: int
    name: str
    scan_path: Path
    staff_path: Path


def read_index(directory: Path) -> list[Page]:
    directory = directory.resolve()
    data = (directory / "!Index").read_bytes()
    if len(data) < 9 or data[:4] != INDEX_MAGIC:
        raise FormatError("Invalid PhotoScore index header")
    version = data[4]
    record_size = INDEX_RECORD_SIZES.get(version)
    if record_size is None:
        raise FormatError(f"Unsupported index version {version}")
    count, = unpack_from("<I", data, 5)
    if len(data) != 9 + count * record_size + 4:
        raise FormatError("Index length does not match the slot count")

    pages = []
    for slot in range(count):
        start = 9 + slot * record_size
        page_id, = unpack_from("<I", data, start + 4)
        title = data[start + 8:start + record_size - 1]
        name = title.decode("utf-16-le", errors="replace").partition("\0")[0]
        if name:
            folder = directory / f"Dir{page_id // 32:04x}"
            pages.append(Page(slot, page_id, name, folder / f"Scan{page_id:04x}",
                              folder / f"Data{page_id:04x}"))
    return pages


def decompress_scan(compressed: bytes) -> bytearray:
    start = len(SCAN_MAGIC)
    if len(compressed) < start + 4 or not compressed.startswith(SCAN_MAGIC):
        raise FormatError("Missing PhotoScore compressed scan header")
    expected, = unpack_from("<I", compressed, start)
    if not SCAN_HEADER_SIZE <= expected <= MAX_SCAN_BYTES:
        raise FormatError(f"Unsupported decoded scan size {expected}")

    cursor = start + 4
    output = bytearray()
    while cursor + 2 <= len(compressed):
        value, repeat = compressed[cursor:cursor + 2]
        cursor += 2
        if len(output) + (repeat or value) > expected:
            raise FormatError("Scan run exceeds the declared decoded size")
        if repeat:
            output.extend(bytes([value]) * repeat)
        else:
            end = cursor + value
            if end > len(compressed):
                raise FormatError("Truncated scan literal run")
            output.extend(compressed[cursor:end])
            cursor = end
    if cursor != len(compressed) or len(output) != expected:
        raise FormatError("Scan size does not match the declared decoded size")
    return output


def read_scan(path: Path) -> Image.Image:
    data = decompress_scan(path.read_bytes())
    last_word, height = unpack_from("<II", data, 32)
    stride = 4 * (last_word + 1)
    end = SCAN_HEADER_SIZE + stride * height
    if not height or end > len(data):
        raise FormatError("Scan raster extends past the decoded payload")
    # A set bit is ink. Bits within a byte run from least to most significant.
    return Image.frombytes("1", (stride * 8, height),
                           bytes(data[SCAN_HEADER_SIZE:end]), "raw", "1;IR")


def read_raster(path: Path) -> Image.Image:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        if "A" in image.getbands() or "transparency" in image.info:
            background = Image.new("RGBA", image.size, "white")
            return Image.alpha_composite(background, image.convert("RGBA")).convert("RGB")
        return image.copy()


def read_staves(path: Path) -> list[Staff]:
    data = path.read_bytes()
    if len(data) < 4:
        raise FormatError("Staff file header is truncated")
    count, version = data[:2]
    footer_size = STAFF_FOOTER_SIZES.get(version)
    if footer_size is None:
        raise FormatError(f"Unsupported staff file version {version}")

    end = len(data) - footer_size
    cursor = 4
    staves = []
    for _ in range(count):
        if cursor + 28 > end:
            raise FormatError("Staff record is truncated")
        left, right, top, bottom, lines = unpack_from("<iiii8xi", data, cursor)
        if not (0 <= left < right and 0 <= top <= bottom and lines > 0):
            raise FormatError("Invalid staff bounds or line count")
        if version == 6:
            size = V6_STAFF_RECORD_SIZES.get(lines)
            if size is None:
                raise FormatError(f"Unverified v6 record layout for {lines} staff lines")
        else:
            size = STAFF_RECORD_SIZES[version]
        staves.append(Staff(left, top, right, bottom, lines))
        cursor += size
    if cursor != end:
        raise FormatError("Staff record lengths do not match the file size")
    return staves


def add_staff_overlay(image: Image.Image, staves: list[Staff]) -> Image.Image:
    overlay = image.convert("RGB")
    pen = ImageDraw.Draw(overlay)
    for staff in staves:
        # A single-line staff has equal top and bottom coordinates.
        top = staff.top - 4 if staff.top == staff.bottom else staff.top
        bottom = staff.bottom + 4 if staff.top == staff.bottom else staff.bottom
        pen.rectangle((staff.left, top, staff.right, bottom), outline="#1469ad", width=3)
    return overlay
