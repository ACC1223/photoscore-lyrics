"""Export timed lyric objects for the companion Sibelius ManuScript plug-in."""

from dataclasses import dataclass
from pathlib import Path

from .lyric_timing import _cover, _span_end


SIGNATURE = "PHOTOSCORE_LYRICS_1"


@dataclass(frozen=True)
class SibeliusTransfer:
    data: bytes
    written: int
    conflicts: tuple[str, ...]


def make_transfer(project, timeline):
    lines = []
    issues = []
    track_for_offset = {note.offset: (staff, voice) for (staff, voice), notes in timeline.voices.items()
                        for note in notes}
    for entry in project.entries:
        if (entry.needs_attention or entry.status == "deleted"
                or (entry.verse == 1 and entry.through_offset is None)):
            continue
        location = f"第 {entry.page} 页 ·「{entry.text}」"
        key = track_for_offset.get(entry.note_offset)
        if key is None:
            issues.append(f"{location}缺少已对照的时序")
            continue
        if entry.verse > 5:
            issues.append(f"{location}需要 Sibelius 自定义歌词样式")
            continue
        staff, voice = key
        notes = timeline.voices[key]
        note = timeline.by_offset[entry.note_offset]
        start = timeline.start(note)
        try:
            end = _span_end(timeline, note, notes, entry.through_offset)
        except ValueError as error:
            issues.append(f"{location} · {error}")
            continue
        extent = _cover(timeline, notes, start, end)
        ticks = [value * 256 for value in (note.beat, end - start, note.duration)]
        if not extent or any(value.denominator != 1 for value in ticks):
            issues.append(f"{location}需要在 Sibelius 核对切分、休止或连音")
            continue
        lines.append((staff, note.bar, *(int(value) for value in ticks), len(extent), voice, entry.verse, entry.text))
    if not lines:
        return SibeliusTransfer(b"", 0, tuple(issues))
    num_staves = timeline.staff_count or max(row.track_index or 0 for page in project.pages for row in page.rows)
    header = f"{SIGNATURE}|{num_staves}|{len(timeline.starts) - 1}"
    records = [header, *("|".join(map(str, line)) for line in sorted(lines))]
    return SibeliusTransfer(("\r\n".join(records) + "\r\n").encode("utf-16"), len(lines), tuple(issues))


def plugin_data() -> bytes:
    source = Path(__file__).with_name("ImportPhotoScoreLyrics.plg").read_text(encoding="utf-8")
    return source.encode("utf-16")
