"""Align lyric attachments on the rhythmic timeline exported by PhotoScore."""

from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
import xml.etree.ElementTree as ET

from .i18n import gettext
from .lyric_project import LyricEntry, LyricProject
from .native_opt import iter_opt_events, read_opt_tracks


NOTE_TYPES = {
    name: Fraction(2) ** exponent for exponent, name in enumerate((
        "256th", "128th", "64th", "32nd", "16th", "eighth", "quarter", "half", "whole", "breve",
    ), start=-6)
}


@dataclass(frozen=True)
class TimedNote:
    bar: int
    beat: Fraction
    duration: Fraction
    tied_in: bool = False
    tied_out: bool = False
    grace: bool = False
    offset: int | None = None


@dataclass(frozen=True)
class Timeline:
    starts: tuple[Fraction, ...]
    voices: dict[tuple[int, int], tuple[TimedNote, ...]]
    by_offset: dict[int, TimedNote]
    issues: dict[tuple[int, int], str]
    staff_count: int | None = None

    def start(self, note):
        return self.starts[note.bar - 1] + note.beat

    def end(self, note):
        return self.start(note) + note.duration


@dataclass(frozen=True)
class CopyResult:
    entries: tuple[LyricEntry, ...]
    conflicts: tuple[str, ...]


def _xml_part(part):
    divisions = 1
    measures = []
    voices = defaultdict(list)
    for bar, measure in enumerate(part.findall("measure"), start=1):
        cursor = end = Fraction(0)
        chord = None
        for element in measure:
            if element.tag == "attributes" and element.find("divisions") is not None:
                divisions = int(element.findtext("divisions"))
                if divisions <= 0:
                    raise ValueError("MusicXML divisions must be positive")
            if element.tag in {"backup", "forward", "note"}:
                duration = Fraction(int(element.findtext("duration", "0")), divisions)
                if element.tag == "backup":
                    cursor -= duration
                elif element.tag == "forward":
                    cursor += duration
                elif element.find("chord") is not None:
                    if chord is not None and element.find("pitch") is not None:
                        chord[3] += 1
                else:
                    chord = None
                    grace = element.find("grace") is not None
                    if element.find("pitch") is not None:
                        ties = {item.get("type") for item in element.findall("tie")}
                        voice = int(element.findtext("voice", "1"))
                        note = TimedNote(bar, cursor, duration, "stop" in ties, "start" in ties, grace)
                        chord = [note, NOTE_TYPES.get(element.findtext("type")), len(element.findall("dot")), 1]
                        voices[voice].append(chord)
                    if not grace:
                        cursor += duration
                end = max(end, cursor)
        measures.append(end)
    return measures, voices


def _match_event_positions(raw_signatures, xml_signatures):
    if raw_signatures == xml_signatures:
        return tuple((index, index) for index in range(len(raw_signatures)))
    if len(raw_signatures) != len(xml_signatures) + 1:
        return ()
    shared_left = 0
    for raw, exported in zip(raw_signatures, xml_signatures):
        if raw != exported:
            break
        shared_left += 1
    shared_right = 0
    for raw, exported in zip(reversed(raw_signatures), reversed(xml_signatures)):
        if raw != exported:
            break
        shared_right += 1
    leftmost_omission = len(xml_signatures) - shared_right
    rightmost_omission = shared_left
    if leftmost_omission > rightmost_omission:
        return ()
    return tuple((index, index) for index in range(leftmost_omission)) + tuple(
        (index + 1, index) for index in range(rightmost_omission, len(xml_signatures)))


def _opt_voices(data, track):
    voices = defaultdict(list)
    for event in iter_opt_events(data, track):
        heads = event.notehead_count
        if heads:
            voice = ((event.data[4] >> 3) & 3) + 1
            raw = event.data[1]
            voices[voice].append((event.offset, Fraction(2) ** (((raw >> 2) & 15) - 5), raw >> 6, heads))
    return voices


def _aligned_positions(raw_items, xml_items):
    return _match_event_positions([item[1:] for item in raw_items], [tuple(item[1:]) for item in xml_items])


def _paired_xml_voices(raw_staves, xml_voices):
    # The PhotoScore export patch offsets lower voice numbers by the highest upper
    # voice number. XML staff numbers describe where the notes are drawn.
    candidates = set()
    for offset in range(1, 5):
        owners = tuple((0, voice) if voice <= offset else (1, voice - offset) for voice in xml_voices)
        if all(_aligned_positions(raw_staves[staff].get(voice, ()), items)
               for (staff, voice), items in zip(owners, xml_voices.values(), strict=True)):
            candidates.add(owners)
    if len(candidates) != 1:
        return None
    staves = ({}, {})
    for (staff, voice), items in zip(candidates.pop(), xml_voices.values(), strict=True):
        staves[staff][voice] = items
    return staves


def _xml_staff_count(part):
    counts = {int(node.text or "0") for node in part.findall("measure/attributes/staves")}
    if not counts:
        return 1
    if counts in ({1}, {2}):
        return counts.pop()
    raise ValueError(gettext("只支持 PhotoScore 导出的单谱表或固定双谱表乐器"))


def load_timeline(project: LyricProject, path: Path) -> Timeline:
    root = ET.parse(path).getroot()
    if root.tag != "score-partwise":
        raise ValueError(gettext("请选择由 PhotoScore 导出的分谱式 MusicXML"))
    parts = root.findall("part")
    tracks = read_opt_tracks(project.data)[1:]
    staff_counts = [_xml_staff_count(part) for part in parts]
    xml_staves = sum(staff_counts)
    if xml_staves != len(tracks):
        raise ValueError(gettext("MusicXML 有 {xml_staves} 条谱表，OPT 有 {opt_staves} 条谱表",
                                 xml_staves=xml_staves, opt_staves=len(tracks)))
    names = {item.get("id"): (item.findtext("part-name") or "").strip()
             for item in root.findall("part-list/score-part")}
    lengths = []
    voices = {}
    by_offset = {}
    issues = {}
    first = 0
    for part, count in zip(parts, staff_counts, strict=True):
        part_tracks = tracks[first:first + count]
        track_indices = range(first + 1, first + count + 1)
        first += count
        for track_index, track in zip(track_indices, part_tracks, strict=True):
            if track.name and names.get(part.get("id")) not in (track.name, track.abbreviation):
                raise ValueError(gettext("MusicXML 与 OPT 的第 {staff} 条谱表名称不同", staff=track_index))
        bars, xml_voices = _xml_part(part)
        if lengths and len(bars) != len(lengths):
            raise ValueError(gettext("MusicXML 的各谱表小节数不同"))
        lengths = [max(first, second) for first, second in zip(lengths, bars)] if lengths else bars
        raw_staves = [_opt_voices(project.data, track) for track in part_tracks]
        xml_staves = (xml_voices,) if count == 1 else _paired_xml_voices(raw_staves, xml_voices)
        if xml_staves is None:
            for track_index, raw_voices in zip(track_indices, raw_staves, strict=True):
                for voice in raw_voices:
                    issues[track_index, voice] = gettext("无法核对 MusicXML 双谱表乐器中该声部的原始谱表")
            continue
        for track_index, track, raw_voices, xml_voices in zip(
                track_indices, part_tracks, raw_staves, xml_staves, strict=True):
            for voice in raw_voices.keys() | xml_voices.keys():
                key = (track_index, voice)
                raw_items = raw_voices.get(voice, ())
                xml_items = xml_voices.get(voice, ())
                pairs = _aligned_positions(raw_items, xml_items)
                if len(pairs) != len(raw_items) or len(pairs) != len(xml_items):
                    issues[key] = gettext("{name} 声部 {voice} 的音符数、时值或和弦与 MusicXML 对照不一致", name=track.name, voice=voice)
                if not pairs:
                    continue
                aligned = tuple(replace(xml_items[xml_index][0], offset=raw_items[raw_index][0])
                                for raw_index, xml_index in pairs)
                voices[key] = aligned
                by_offset.update({note.offset: note for note in aligned})
    if not voices or not lengths:
        raise ValueError(gettext("MusicXML 和 OPT 没有一致的声部时序"))
    starts = [Fraction(0)]
    for length in lengths:
        starts.append(starts[-1] + length)
    return Timeline(tuple(starts), voices, by_offset, issues, len(tracks))


def _span_end(timing, note, source, explicit=None):
    if explicit is not None:
        through = timing.by_offset.get(explicit)
        if through is None or through not in source or timing.start(through) < timing.start(note):
            raise ValueError(gettext("歌词的延伸音符无有效时序"))
        return timing.end(through)
    end = timing.end(note)
    if note.tied_out:
        for following in source[source.index(note) + 1:]:
            if not following.tied_in or timing.start(following) != end:
                break
            end = timing.end(following)
            if not following.tied_out:
                break
    return end


def _cover(timing, notes, start, end):
    selected = []
    position = start
    for note in notes:
        if note.grace or timing.start(note) < start:
            continue
        if timing.start(note) != position or (not selected and note.tied_in):
            break
        position = timing.end(note)
        selected.append(note)
        if position >= end:
            break
    return selected if position == end else []


def copy_across_voices(project: LyricProject, timing: Timeline, source, target, verse: int, *,
                       page=None) -> CopyResult:
    if source == target:
        raise ValueError(gettext("请选择不同的目标声部"))
    for voice in (source, target):
        if voice not in timing.voices:
            raise ValueError(timing.issues.get(voice, gettext("此声部缺少 MusicXML 时序")))
    src = timing.voices[source]
    dst = timing.voices[target]
    source_offsets = {note.offset: note for note in src}
    occupied = {entry.note_offset for entry in project.entries
                if entry.verse == verse and entry.status != "deleted" and entry.note_offset is not None}
    proposals = []
    conflicts = []
    for entry in project.entries:
        if (entry.verse != verse or entry.needs_attention or entry.status == "deleted"
                or (page is not None and entry.page != page)):
            continue
        raw = source_offsets.get(entry.note_offset)
        if raw is None:
            anchor = project.notes.get(entry.note_offset)
            if anchor and anchor[2] is not None:
                source_page, source_row, note = anchor
                staff = project.pages[source_page - 1].rows[source_row - 1].track_index
                if (staff, note.voice) == source:
                    conflicts.append(gettext("第 {page} 页 ·「{text}」缺少可验证的源拍位", page=entry.page, text=entry.text))
            continue
        beginning = timing.start(raw)
        end = _span_end(timing, raw, src, entry.through_offset)
        covered = _cover(timing, dst, beginning, end) if end > beginning and not raw.grace else []
        if (not covered or any(note.offset in occupied for note in covered)
                or covered[0].offset not in project.notes or covered[-1].offset not in project.notes):
            conflicts.append(gettext("第 {bar} 小节 ·「{text}」的目标节奏或歌词需要核对", bar=raw.bar, text=entry.text))
            continue
        anchor = covered[0].offset
        end_anchor = covered[-1].offset
        target_page, target_row, _ = project.notes[anchor]
        proposals.append(LyricEntry(target_page, target_row, verse, entry.text, anchor, end_anchor if end_anchor != anchor else None))
        occupied.update(note.offset for note in covered)
    return CopyResult(tuple(proposals), tuple(conflicts))
