"""The score anchors and editable annotations used by the lyrics workbench."""

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path

from .i18n import gettext
from .cache import read_raster, read_scan
from .files import write_bytes
from .native_lyric_patch import (PAGE_HEADER, LyricAttachment, _match_page_staves, _page_layout,
                                 _pages, build_lyric_copy)
from .native_opt import LYRIC_OPCODE, MANUSCRIPT_PREFIX, decode_opt_lyric, read_opt_tracks
from .pdf_source import read_pdf_page


Bounds = tuple[int, int, int, int]
LYRIC_LANGUAGES = (("zh", "中文"), ("en", "英文"), ("ja", "日文"))
DEFAULT_LANGUAGES = ("zh",)


def _overlapping_words(first: Bounds, second: Bounds) -> bool:
    x0, y0, x1, y1 = first
    a0, b0, a1, b1 = second
    overlap = max(0, min(x1, a1) - max(x0, a0)) * max(0, min(y1, b1) - max(y0, b0))
    return overlap > 0 and overlap * 2 >= min((x1 - x0) * (y1 - y0), (a1 - a0) * (b1 - b0))


@dataclass(frozen=True)
class LyricNote:
    offset: int
    box_index: int
    voice: int
    bounds: Bounds
    text: str | None
    notehead_count: int = 1

    @property
    def midpoint(self) -> float:
        return (self.bounds[0] + self.bounds[2]) / 2


@dataclass(frozen=True)
class StaffRow:
    index: int
    track_index: int | None
    track_name: str
    bounds: Bounds
    notes: tuple[LyricNote, ...]
    error: str | None = None

    def lyric_anchor(self, x: float, voice: int | None = None) -> LyricNote | None:
        height = self.bounds[3] - self.bounds[1]
        nearby = [(abs(note.midpoint - x), note) for note in self.notes
                  if (voice is None or note.voice == voice) and abs(note.midpoint - x) <= height * .50]
        if not nearby:
            return None
        distance, closest = min(nearby, key=lambda pair: pair[0])
        tied = [note for gap, note in nearby if gap - distance < height * .11]
        if len(tied) == 1:
            return closest
        chords = [note for note in tied if note.notehead_count > 1 and note.bounds[0] <= x <= note.bounds[2]]
        return chords[0] if len(chords) == 1 else None


@dataclass(frozen=True)
class LyricPage:
    number: int
    cache_index: int
    dpi: int
    rows: tuple[StaffRow, ...]
    error: str | None = None

    def note_at(self, x: float, y: float, padding: float) -> int | None:
        candidates = []
        for row in self.rows:
            for note in row.notes:
                x0, y0, x1, y1 = note.bounds
                dx = max(x0 - x, x - x1, 0)
                dy = max(y0 - y, y - y1, 0)
                if dx <= padding and dy <= padding:
                    center_distance = abs(note.midpoint - x) + abs((y0 + y1) / 2 - y)
                    candidates.append((dx + dy, center_distance, note.offset))
        return min(candidates)[2] if candidates else None


@dataclass(frozen=True)
class LyricEntry:
    page: int
    row: int
    verse: int
    text: str
    note_offset: int | None = None
    through_offset: int | None = None
    bounds: Bounds | None = None
    confidence: float = 1
    status: str = "manual"

    @property
    def needs_review(self) -> bool:
        return self.note_offset is not None and self.status == "review"

    @property
    def needs_anchor(self) -> bool:
        return self.note_offset is None and self.status != "deleted"

    @property
    def needs_attention(self) -> bool:
        return self.needs_review or self.needs_anchor


class LyricProject:
    def __init__(self, score: Path, cache: Path | None, image_source: Path | None = None):
        self.score = score.resolve()
        self.cache = cache
        self.image_source = image_source
        self.timing_source: Path | None = None
        self.data = self.score.read_bytes()
        self.fingerprint = sha256(self.data).hexdigest()
        self.pages = _read_layout(self.data)
        self.notes = {note.offset: (page.number, row.index, note) for page in self.pages
                      for row in page.rows for note in row.notes}
        self.original_entries = tuple(LyricEntry(page, row, 1, note.text, offset, status="original")
                                      for offset, (page, row, note) in self.notes.items() if note.text)
        self.entries = list(self.original_entries)
        self.scan_languages = DEFAULT_LANGUAGES
        self.scanned_pages: set[int] = set()
        self.scan_issues: dict[int, str] = {}

    def raster(self, page_number: int):
        page = self.pages[page_number - 1]
        if self.image_source is None:
            if self.cache:
                folder = self.cache / f"Dir{page.cache_index // 32:04x}"
                path = folder / f"Scan{page.cache_index:04x}"
                if path.is_file():
                    return read_scan(path), 1.0
            raise ValueError(gettext("第 {page} 页缺少对应扫描图，请选择原谱 PDF 或图片", page=page.number))
        if self.image_source.suffix.lower() == ".pdf":
            image, page_count = read_pdf_page(self.image_source, page_number)
            if page_count != len(self.pages):
                raise ValueError(gettext("原谱 PDF 有 {pdf_pages} 页，OPT 有 {opt_pages} 页",
                                         pdf_pages=page_count, opt_pages=len(self.pages)))
            return image, page.dpi / 300
        if len(self.pages) != 1:
            raise ValueError(gettext("图片输入适用于单页乐谱，多页乐谱可使用缓存或同页序的 PDF"))
        return read_raster(self.image_source), 1.0

    def entries_after_scan(self, entries, page, proposals, only_row=None, *, keep_existing=False):
        def in_scope(entry):
            return entry.page == page and (only_row is None or entry.row == only_row)

        if keep_existing:
            protected = [entry for entry in entries if in_scope(entry)]
            result = list(entries)
            reviews = {(entry.note_offset, entry.verse, entry.text): index
                       for index, entry in enumerate(entries) if in_scope(entry) and entry.needs_review}
            occupied = {(entry.note_offset, entry.verse) for entry in protected if entry.note_offset is not None}
            boxes = {}
            for entry in protected:
                if entry.bounds:
                    boxes.setdefault((entry.row, entry.verse), []).append(entry.bounds)
            for proposal in proposals:
                if (proposal.note_offset, proposal.verse) in occupied:
                    index = reviews.get((proposal.note_offset, proposal.verse, proposal.text))
                    if index is not None and proposal.status == "draft":
                        result[index] = replace(result[index], status="draft", confidence=proposal.confidence)
                    continue
                if proposal.bounds and any(_overlapping_words(proposal.bounds, box)
                                           for box in boxes.get((proposal.row, proposal.verse), ())):
                    continue
                result.append(proposal)
            return result

        originals = [entry for entry in self.original_entries if in_scope(entry)]
        occupied = {(entry.note_offset, entry.verse) for entry in originals}
        return ([entry for entry in entries if not in_scope(entry)] + originals
                + [entry for entry in proposals if (entry.note_offset, entry.verse) not in occupied])

    def replace_page_scan(self, page: int, proposals: list[LyricEntry], only_row=None, *, keep_existing=False) -> None:
        self.entries = self.entries_after_scan(self.entries, page, proposals, only_row, keep_existing=keep_existing)
        if only_row is None:
            self.scanned_pages.add(page)
        self.scan_issues.pop(page, None)

    def opt_copy(self) -> bytes:
        changes = []
        for entry in self.entries:
            if entry.verse != 1 or entry.note_offset is None or entry.status in {"original", "review"}:
                continue
            page, _, anchor = self.notes[entry.note_offset]
            if entry.status == "deleted" and not anchor.text:
                continue
            changes.append(LyricAttachment(page, anchor.offset, anchor.box_index, entry.text))
        return build_lyric_copy(self.data, tuple(changes), update_existing=True) if changes else self.data

    def suggest_anchor(self, entry, voice=None):
        if entry.note_offset is not None or not entry.bounds:
            return entry.note_offset
        row = self.pages[entry.page - 1].rows[entry.row - 1]
        x = (entry.bounds[0] + entry.bounds[2]) / 2
        height = row.bounds[3] - row.bounds[1]
        occupied = set()
        nearby = []
        for assigned in self.entries:
            if (assigned.page, assigned.row, assigned.verse) != (entry.page, entry.row, entry.verse):
                continue
            if assigned.note_offset is None or assigned.status == "deleted":
                continue
            occupied.add(assigned.note_offset)
            anchor = self.notes[assigned.note_offset][2]
            if assigned.status != "review":
                nearby.append((abs(anchor.midpoint - x), anchor.voice))
        if voice is None:
            context = [hint for distance, hint in sorted(nearby)[:4] if distance <= height * 6]
            if len(context) >= 2 and len(set(context)) == 1:
                voice = context[0]
        anchor = row.lyric_anchor(x, voice)
        return anchor.offset if anchor is not None and anchor.offset not in occupied else None

    def save(self, path: Path):
        if not path.name.lower().endswith(".lyrics.json"):
            raise ValueError(gettext("歌词工程文件名须以 .lyrics.json 结尾"))
        if path.exists() and self.score.samefile(path):
            raise ValueError(gettext("请选择独立于原始 OPT 的歌词工程文件"))
        payload = {
            "version": 1, "score": str(self.score), "sha256": self.fingerprint,
            "cache": str(self.cache) if self.cache is not None else None,
            "image_source": str(self.image_source) if self.image_source is not None else None,
            "timing_source": str(self.timing_source) if self.timing_source is not None else None,
            "scan_languages": self.scan_languages,
            "lyrics": [asdict(entry) for entry in self.entries], "scanned_pages": sorted(self.scanned_pages),
            "scan_issues": self.scan_issues,
        }
        write_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    @classmethod
    def open(cls, path: Path):
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if payload["version"] != 1:
            raise ValueError(gettext("此歌词工程使用了其他版本"))
        project = cls(Path(payload["score"]), Path(payload["cache"]) if payload.get("cache") else None,
                      Path(payload["image_source"]) if payload.get("image_source") else None)
        if project.fingerprint != payload["sha256"]:
            raise ValueError(gettext("原始 OPT 已变动，请用创建工程时的 OPT 打开"))
        unique = set()
        entries = []
        for item in payload["lyrics"]:
            entry = LyricEntry(**item)
            if entry.status in {"manual", "review", "draft"} and entry.note_offset is None:
                entry = replace(entry, status="unassigned")
            if entry.bounds is not None:
                entry = replace(entry, bounds=tuple(entry.bounds))
            if not (1 <= entry.page <= len(project.pages)
                    and 1 <= entry.row <= len(project.pages[entry.page - 1].rows) and 1 <= entry.verse <= 99
                    and entry.status in {"original", "manual", "unassigned", "draft", "review", "deleted"}):
                raise ValueError(gettext("歌词工程包含无效的页码、谱表或段落"))
            if entry.note_offset is not None:
                anchor = project.notes.get(entry.note_offset)
                pair = (entry.note_offset, entry.verse)
                if anchor is None or anchor[:2] != (entry.page, entry.row) or pair in unique:
                    raise ValueError(gettext("歌词工程包含无效或重复的音符挂接"))
                unique.add(pair)
            entries.append(entry)
        project.entries = entries
        languages = payload.get("scan_languages", DEFAULT_LANGUAGES)
        if not isinstance(languages, (list, tuple)) or not languages:
            raise ValueError(gettext("歌词工程包含无效的扫描语言"))
        project.scan_languages = tuple(code for code, _ in LYRIC_LANGUAGES if code in languages)
        if len(project.scan_languages) != len(languages):
            raise ValueError(gettext("歌词工程包含无效的扫描语言"))
        project.timing_source = Path(payload["timing_source"]) if payload.get("timing_source") else None
        project.scanned_pages = set(payload.get("scanned_pages", []))
        project.scan_issues = {int(page): message for page, message in payload.get("scan_issues", {}).items()}
        return project


def _read_layout(source: bytes) -> tuple[LyricPage, ...]:
    if not source.startswith(MANUSCRIPT_PREFIX):
        raise ValueError(gettext("请选择 PhotoScore 正常另存的 V5 OPT 文件"))
    tracks = read_opt_tracks(source)
    if len(tracks) < 2:
        raise ValueError(gettext("OPT 没有可校对的谱表"))
    track_indices = {track: index for index, track in enumerate(tracks)}
    pages = []
    for page, (position, end, secondary) in enumerate(_pages(source, tracks[-1].event_end), start=1):
        _, cache_index, dpi, _, _ = PAGE_HEADER.unpack_from(source, position)
        payload = source[position + PAGE_HEADER.size:end]
        try:
            layout = _page_layout(payload, secondary)
            aligned = _match_page_staves(source, tracks, page, layout, dpi)
        except ValueError as error:
            pages.append(LyricPage(page, cache_index, dpi, (), str(error)))
            continue
        rows = []
        for row, (staff, match) in enumerate(zip(layout.staves, aligned, strict=True), start=1):
            bounds = layout.scan_bounds(staff.bounds)
            if staff.line_count != 5 or staff.box_range is None:
                error = gettext("此谱表没有已匹配的五线谱符号框")
                rows.append(StaffRow(row, None, "", bounds, (), error))
                continue
            first, limit = staff.box_range
            if match is None:
                rows.append(StaffRow(row, None, "", bounds, (), gettext("此谱表的音符与符号框无法唯一对应")))
                continue
            track, events = match
            notes = []
            for index, (event, (x0, x1, y0, y1)) in enumerate(zip(events, layout.boxes[first:limit], strict=True)):
                heads = event.notehead_count
                if not heads or not (0 <= x0 < x1 and 0 <= y0 < y1):
                    continue
                following = events[index + 1] if index + 1 < len(events) else None
                lyric = decode_opt_lyric(following).text if following is not None and following.opcode == LYRIC_OPCODE else None
                voice = ((event.data[4] >> 3) & 3) + 1
                notes.append(LyricNote(event.offset, first + index, voice, layout.scan_bounds((x0, y0, x1, y1)),
                                       lyric, heads))
            rows.append(StaffRow(row, track_indices[track], track.name, bounds, tuple(notes)))
        pages.append(LyricPage(page, cache_index, dpi, tuple(rows)))
    return tuple(pages)
