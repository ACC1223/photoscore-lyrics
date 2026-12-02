"""Align one cropped OCR lyric row with a PhotoScore staff row."""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import sys

from .files import write_bytes
from .native_lyric_patch import LyricAttachment, PAGE_HEADER, _match_page_staves, _page_layout, _pages
from .native_opt import LYRIC_OPCODE, MANUSCRIPT_PREFIX, read_opt_tracks


def plan_lyrics(source, recognition, staff_row, opt_page=None, source_dpi=None):
    if not source.startswith(MANUSCRIPT_PREFIX):
        raise ValueError("Use a regular .opt file saved from PhotoScore")
    angle = recognition.get("text_angle")
    if angle is not None and (not isfinite(angle) or abs(angle) > 2):
        raise ValueError("Straighten the source image before aligning the lyric row")
    tracks = read_opt_tracks(source)
    if len(tracks) < 2:
        raise ValueError("The score has no musical staves")
    pages = _pages(source, tracks[-1].event_end)
    page = recognition["page"] if opt_page is None else opt_page
    if not 1 <= page <= len(pages):
        raise ValueError(f"Missing score page {page}")
    position, end, secondary_id = pages[page - 1]
    _, _, layout_dpi, _, _ = PAGE_HEADER.unpack_from(source, position)
    dpi = source_dpi if source_dpi is not None else recognition.get("render_dpi") or layout_dpi
    if not layout_dpi or not isfinite(dpi) or dpi <= 0:
        raise ValueError("A positive source and score DPI are required")
    scale = layout_dpi / dpi

    layout = _page_layout(source[position + PAGE_HEADER.size:end], secondary_id)
    if not 1 <= staff_row <= len(layout.staves):
        raise ValueError(f"Page {page} has {len(layout.staves)} staff rows")
    staff = layout.staves[staff_row - 1]
    if staff.line_count != 5 or staff.box_range is None:
        raise ValueError("The selected staff row has no verified five-line symbol range")
    first, limit = staff.box_range
    _, top, _, bottom = layout.scan_bounds(staff.bounds)
    match = _match_page_staves(source, tracks, page, layout, layout_dpi)[staff_row - 1]
    if match is None:
        raise ValueError("The selected staff row has no unique event-to-page-box alignment")
    track, events = match
    candidates = []
    for index, (event, box) in enumerate(zip(events, layout.boxes[first:limit], strict=True)):
        if (event.notehead_count
                and (index + 1 >= len(events) or events[index + 1].opcode != LYRIC_OPCODE)):
            left, right, y0, y1 = box
            if 0 <= left < right and 0 <= y0 < y1:
                candidates.append(((left + right) / 2 + layout.scan_offset[0], event.offset, first + index))
    if not candidates:
        raise ValueError("No positioned pitched notes are available on this staff row")
    words = []
    for line in recognition["lines"]:
        for word in line["words"]:
            left, y0, right, y1 = word["bounds"]
            label = word["text"].strip()
            if label:
                if not (all(isfinite(value) for value in (left, y0, right, y1))
                        and 0 <= left < right and 0 <= y0 < y1):
                    raise ValueError(f"Invalid OCR bounds for {label!r}")
                words.append(((left + right) * scale / 2, (y0 + y1) * scale / 2, label))
    if not words:
        raise ValueError("The OCR result has no text")
    staff_height = bottom - top
    if (max(word[1] for word in words) - min(word[1] for word in words) > staff_height / 2
            or any(y < bottom - staff_height / 4 or y > bottom + 2 * staff_height for _, y, _ in words)):
        raise ValueError("Crop a single lyric row just below the selected staff")

    attachments = []
    previous = -1
    for x, _, label in sorted(words):
        distances = sorted((abs(center - x), offset, index) for center, offset, index in candidates)
        distance, offset, index = distances[0]
        if (distance > staff_height * .45 or offset <= previous
                or (len(distances) > 1 and distances[1][0] - distance < staff_height / 12)):
            raise ValueError(f"Ambiguous note for {label!r} at x={x:.1f} on {track.name}")
        attachments.append(LyricAttachment(page, offset, index, label))
        previous = offset
    return {"source_sha256": sha256(source).hexdigest(), "lyrics": [asdict(item) for item in attachments]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="saved PhotoScore .opt")
    parser.add_argument("recognition", type=Path, help="JSON created by lyrics_ocr")
    parser.add_argument("--staff-row", type=int, required=True, help="one-based staff row from the top of the page")
    parser.add_argument("--opt-page", type=int, help="score page if its number differs from the image page")
    parser.add_argument("--source-dpi", type=float, help="OCR source DPI if different from the score layout")
    parser.add_argument("--output", type=Path, required=True, help="reviewable JSON attachment plan")
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != ".json":
            raise ValueError("The attachment plan must have the .json extension")
        for path in (args.source, args.recognition):
            if args.output.resolve() == path.resolve() or (args.output.exists() and args.output.samefile(path)):
                raise ValueError("Choose a plan output separate from both inputs")
        recognition = json.loads(args.recognition.read_text(encoding="utf-8-sig"))
        plan = plan_lyrics(args.source.read_bytes(), recognition, args.staff_row, args.opt_page, args.source_dpi)
        write_bytes(args.output, (json.dumps(plan, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
