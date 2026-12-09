"""Apply reviewed lyric attachments to a saved PhotoScore v5 file."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct, pack, unpack_from
import sys

from .i18n import gettext
from .native_opt import (LYRIC_OPCODE, MANUSCRIPT_PREFIX, NativeLyric, encode_opt_lyric,
                         iter_opt_events, read_opt_tracks)


PAGE_HEADER = Struct("<HHHII")
BOX = Struct("<4i")
TRAILER_BYTES = 16
STAFF_GEOMETRY_SIZES = {1: 2120, 5: 10312}


@dataclass(frozen=True)
class LyricAttachment:
    page: int
    note_offset: int
    note_box_index: int
    text: str


@dataclass(frozen=True)
class PageStaff:
    bounds: tuple[int, int, int, int]
    line_count: int
    box_range: tuple[int, int] | None


@dataclass(frozen=True)
class PageLayout:
    table: int
    boxes: tuple[tuple[int, int, int, int], ...]
    metadata: bytes
    staves: tuple[PageStaff, ...]
    scan_offset: tuple[int, int]

    def scan_bounds(self, bounds: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        left, top, right, bottom = bounds
        dx, dy = self.scan_offset
        return left + dx, top + dy, right + dx, bottom + dy


def _pages(data: bytes, after_staves: int) -> tuple[tuple[int, int, int], ...]:
    if after_staves + 4 > len(data):
        raise ValueError("Missing PhotoScore system grouping")
    references = after_staves + 4 + unpack_from("<I", data, after_staves)[0]
    matches = []
    for count in range(1, min(400, (len(data) - references - 4) // 8) + 1):
        count_offset = references + 8 * count
        if unpack_from("<I", data, count_offset)[0] != count:
            continue
        page_ids = unpack_from(f"<{count}I", data, references)
        secondary_ids = unpack_from(f"<{count}I", data, references + count * 4)
        pos = count_offset + 4
        pages = []
        for page_id, secondary_id in zip(page_ids, secondary_ids, strict=True):
            start = pos + PAGE_HEADER.size
            if start > len(data):
                break
            kind, _, _, actual_id, length = PAGE_HEADER.unpack_from(data, pos)
            end = start + length
            if kind != 8 or actual_id != page_id or length < 28 or end > len(data):
                break
            width, height = unpack_from("<II", data, end - TRAILER_BYTES)
            if not width or not height:
                break
            pages.append((pos, end, secondary_id))
            pos = end
        if pos == len(data) and len(pages) == count:
            matches.append(tuple(pages))
    if len(matches) != 1:
        raise ValueError("Could not locate a unique set of embedded PhotoScore pages")
    return matches[0]


def _page_layout(data: bytes, secondary_id: int) -> PageLayout:
    geometry = []
    start = 4
    if len(data) < start + 24:
        raise ValueError(gettext("PhotoScore 页面数据不完整"))
    dx, dy = unpack_from("<ii", data, len(data) - 8)
    while start + 24 <= len(data):
        count = unpack_from("<I", data, start)[0]
        box_start = start + 4
        box_end = box_start + count * BOX.size
        if box_end + 4 + 4 * count + TRAILER_BYTES == len(data):
            if unpack_from("<I", data, box_end)[0] == secondary_id:
                boxes = tuple(BOX.iter_unpack(data[box_start:box_end]))
                staves = _match_staff_markers(geometry, boxes, dy)
                if staves is not None:
                    return PageLayout(start, boxes, data[box_end + 4:-TRAILER_BYTES], staves, (dx, dy))
        if start + 28 > len(data):
            break
        left, right, top, bottom, _, _, lines = unpack_from("<7i", data, start)
        size = STAFF_GEOMETRY_SIZES.get(lines)
        if size is None or left >= right or top > bottom or (lines == 5 and top == bottom):
            break
        end = start + size
        if end > len(data) or unpack_from("<ii", data, end - 8) != (-1, -1):
            break
        geometry.append(((left, top, right, bottom), lines))
        start = end
    raise ValueError(gettext("无法读取此页的谱表位置和符号框"))


def _match_staff_markers(geometry, boxes, dy):
    starts = [index for index, box in enumerate(boxes) if box[:2] == (-100, -99)]
    if boxes and (not starts or starts[0] != 0):
        return None
    ranges = iter(zip(starts, starts[1:] + [len(boxes)]))
    group = next(ranges, None)
    staves = []
    for bounds, lines in geometry:
        # Marker boxes use scan coordinates. The other symbol boxes use the page origin.
        marker = (bounds[1] + dy, bounds[3] + dy)
        if group is not None and boxes[group[0]][2:] == marker:
            staves.append(PageStaff(bounds, lines, group))
            group = next(ranges, None)
        else:
            staves.append(PageStaff(bounds, lines, None))
    return tuple(staves) if group is None else None


def _page_staff_streams(source, tracks, page):
    candidates = []
    for track in tracks[1:]:
        page_number = 1
        events = None
        for event in iter_opt_events(source, track):
            if event.opcode == 0x88:
                page_number += 1
                if page_number > page:
                    break
                continue
            if page_number != page:
                continue
            if event.opcode == 0x87:
                if len(event.data) < 7:
                    raise ValueError(f"Incomplete staff row at {event.offset:#x}")
                height_code, = unpack_from("<H", event.data, 5)
                events = [event]
                candidates.append((height_code, track, events))
            elif event.opcode not in (0x80, 0x90) and events is not None:
                events.append(event)
    return sorted(candidates, key=lambda candidate: candidate[0])


def _match_page_staves(source, tracks, page, layout, dpi):
    if dpi <= 0:
        raise ValueError(gettext("此页缺少有效的扫描 DPI"))
    candidates = _page_staff_streams(source, tracks, page)
    # The system header stores vertical positions at 63.5 units per inch.
    expected = [round(staff.bounds[1] * 63.5 / dpi) for staff in layout.staves]
    counts = [staff.box_range[1] - staff.box_range[0] if staff.box_range else 0 for staff in layout.staves]
    if len(candidates) == len(expected) >= 2:
        heights = [height for height, _, _ in candidates]
        offsets = [height - top for height, top in zip(heights, expected, strict=True)]
        # Some re-cropped pages keep the old staff-stream origin. Use the common
        # offset only when every staff has a uniquely ordered, exact box count.
        if (max(offsets) - min(offsets) <= 1 and abs(offsets[0]) > 1
                and heights == sorted(set(heights)) and expected == sorted(set(expected))
                and counts == [len(events) for _, _, events in candidates]):
            return [(track, events) for _, track, events in candidates]

    aligned = []
    for top, count in zip(expected, counts, strict=True):
        matches = [(track, events) for height, track, events in candidates
                   if abs(height - top) <= 1 and len(events) == count]
        aligned.append(matches[0] if len(matches) == 1 else None)
    return aligned


def _validate_page_targets(source, tracks, page, layout, dpi, targets):
    unverified = targets.copy()
    aligned = _match_page_staves(source, tracks, page, layout, dpi)
    for staff, match in zip(layout.staves, aligned, strict=True):
        if staff.box_range is None:
            continue
        first, limit = staff.box_range
        indices = [index for index in targets if first <= index < limit]
        if indices:
            if match is None:
                raise ValueError("The selected staff row has no unique event-to-page-box alignment")
            _, events = match
            for index in indices:
                if events[index - first].offset != unverified.pop(index):
                    raise ValueError(f"Page {page} symbol box {index} does not match the target note")
    if unverified:
        raise ValueError(f"Missing page {page} symbol box {next(iter(unverified))}")


def _edit_page_lyrics(payload: bytes, secondary_id: int, layout: PageLayout,
                     indices: set[int], removals: set[int]) -> bytes:
    boxes = layout.boxes
    for index in indices:
        if not 0 <= index < len(boxes):
            raise ValueError(f"Missing page symbol box {index}")
        left, right, top, bottom = boxes[index]
        if not (0 <= left < right and 0 <= top < bottom):
            raise ValueError(f"Page symbol box {index} is outside the supported geometry")
    new_boxes = bytearray()
    new_metadata = bytearray()
    for index, box in enumerate(boxes):
        if index in removals:
            if box[:2] == (-100, -99):
                raise ValueError("The lyric symbol box points to a system boundary")
            continue
        new_boxes += BOX.pack(*box)
        new_metadata += layout.metadata[index * 4:index * 4 + 4]
        if index in indices:
            left, _, _, bottom = box
            new_boxes += BOX.pack(left, left + 50, bottom, bottom)
            new_metadata += bytes(4)
    return (payload[:layout.table] + pack("<I", len(boxes) + len(indices) - len(removals)) + new_boxes
            + pack("<I", secondary_id) + new_metadata + payload[-TRAILER_BYTES:])


def build_lyric_copy(source: bytes, attachments: tuple[LyricAttachment, ...], *,
                     update_existing: bool = False) -> bytes:
    if not source.startswith(MANUSCRIPT_PREFIX):
        raise ValueError("Use a regular .opt file saved from PhotoScore")
    if not attachments:
        raise ValueError("The attachment plan is empty")
    tracks = read_opt_tracks(source)
    if len(tracks) < 2:
        raise ValueError("The score has no musical staves")
    pages = _pages(source, tracks[-1].event_end)
    by_offset = {}
    by_page = defaultdict(dict)
    for lyric in attachments:
        if (type(lyric.page) is not int or type(lyric.note_offset) is not int
                or type(lyric.note_box_index) is not int or not isinstance(lyric.text, str)):
            raise ValueError("An attachment needs an integer page, note offset, symbol box index and lyric text")
        if not 1 <= lyric.page <= len(pages):
            raise ValueError(f"Missing score page {lyric.page}")
        if lyric.note_offset in by_offset or lyric.note_box_index in by_page[lyric.page]:
            raise ValueError("The attachment plan repeats a target note or symbol box")
        by_offset[lyric.note_offset] = (encode_opt_lyric(NativeLyric(lyric.text, 0, -4))
                                       if lyric.text or not update_existing else b"")
        by_page[lyric.page][lyric.note_box_index] = lyric.note_offset

    edits = []
    insertions = set()
    deletions = set()
    for track in tracks[1:]:
        records = list(iter_opt_events(source, track))
        added_bytes = 0
        for index, event in enumerate(records):
            if event.offset not in by_offset:
                continue
            if not event.notehead_count:
                raise ValueError(f"Event at {event.offset:#x} is not a pitched note or chord")
            record = by_offset.pop(event.offset)
            start = event.offset + len(event.data)
            next_event = records[index + 1] if index + 1 < len(records) else None
            if next_event is not None and next_event.opcode == LYRIC_OPCODE:
                if not update_existing:
                    raise ValueError(f"Note at {event.offset:#x} already has a lyric")
                if index + 2 < len(records) and records[index + 2].opcode == LYRIC_OPCODE:
                    raise ValueError(f"Note at {event.offset:#x} already has multiple lyric records")
                if record:
                    record = record[:3] + next_event.data[3:5] + record[5:]
                else:
                    deletions.add(event.offset)
                end = start + len(next_event.data)
            else:
                if not record:
                    raise ValueError(f"Note at {event.offset:#x} has no existing lyric to remove")
                insertions.add(event.offset)
                end = start
            edits.append((start, end, record))
            added_bytes += len(record) - (end - start)
        if added_bytes:
            length = track.event_end - track.event_start + added_bytes
            edits.append((track.length_offset, track.event_start, pack("<I", length)))
    if by_offset:
        raise ValueError(f"No pitched record begins at {next(iter(by_offset)):#x}")

    for page_number, targets in by_page.items():
        position, end, secondary_id = pages[page_number - 1]
        _, _, dpi, _, _ = PAGE_HEADER.unpack_from(source, position)
        start = position + PAGE_HEADER.size
        page = source[start:end]
        layout = _page_layout(page, secondary_id)
        _validate_page_targets(source, tracks, page_number, layout, dpi, targets)
        inserted = {index for index, offset in targets.items() if offset in insertions}
        removed = {index + 1 for index, offset in targets.items() if offset in deletions}
        if inserted or removed:
            if any(not 0 <= index < len(layout.boxes) for index in removed):
                raise ValueError("An existing lyric has no page symbol box")
            payload = _edit_page_lyrics(page, secondary_id, layout, inserted, removed)
            _page_layout(payload, secondary_id)
            edits.append((start - 4, end, pack("<I", len(payload)) + payload))

    chunks = []
    position = 0
    for start, end, replacement in sorted(edits):
        chunks.extend((source[position:start], replacement))
        position = end
    output = b"".join((*chunks, source[position:]))
    output_tracks = read_opt_tracks(output)
    _pages(output, output_tracks[-1].event_end)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path, help="JSON with source_sha256 and a lyrics list")
    parser.add_argument("--output", type=Path, required=True, help="new .opt path")
    args = parser.parse_args()
    try:
        source = args.source.read_bytes()
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        if plan["source_sha256"].lower() != sha256(source).hexdigest():
            raise ValueError("The attachment plan belongs to a different score file")
        attachments = tuple(LyricAttachment(**lyric) for lyric in plan["lyrics"])
        if args.output.suffix.lower() != ".opt":
            raise ValueError("The output must have the .opt extension")
        output = build_lyric_copy(source, attachments)
        with args.output.open("xb") as destination:
            destination.write(output)
    except (OSError, TypeError, ValueError, AttributeError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
