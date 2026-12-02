"""Read lyric syllables in the space beneath each PhotoScore staff."""

from collections import Counter
from dataclasses import dataclass
from math import ceil, floor
import re
from unicodedata import east_asian_width, normalize

from .lyric_project import DEFAULT_LANGUAGES, Bounds, LyricEntry, LyricPage, StaffRow


HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
KANA = "ぁ-ゖゝゞァ-ヺーヽヾ々"
SMALL_KANA = "ぁぃぅぇぉゃゅょゎァィゥェォャュョヮ"
LATIN = "A-Za-zÀ-ÖØ-öø-ɏḀ-ỿ"
SYLLABLE = re.compile(
    rf"(?P<han>[{HAN}])|(?P<kana>[{KANA}][{SMALL_KANA}]?)|(?P<latin>[{LATIN}]+(?:['’][{LATIN}]+)*)"
)
LATIN_START = re.compile(rf"^[{LATIN}]")
LATIN_END = re.compile(rf"[{LATIN}]$")
LANGUAGE_GROUPS = {"zh": {"han"}, "en": {"latin"}, "ja": {"han", "kana"}}


@dataclass(frozen=True)
class Word:
    text: str
    bounds: Bounds
    confidence: float

    @property
    def x(self):
        return (self.bounds[0] + self.bounds[2]) / 2

    @property
    def y(self):
        return (self.bounds[1] + self.bounds[3]) / 2


def _join_apostrophes(tokens):
    words = []
    for token in tokens:
        if len(words) >= 2 and words[-1]["text"] in {"'", "’"} and token.get("line") is not None:
            before, quote = words[-2:]
            if (before.get("line") == quote.get("line") == token["line"]
                    and LATIN_END.search(before["text"]) and LATIN_START.match(token["text"])):
                x0, y0, _, y1 = before["bounds"]
                _, b0, x1, b1 = token["bounds"]
                words[-2:] = [{"text": before["text"] + quote["text"] + token["text"],
                               "bounds": (x0, min(y0, b0), x1, max(y1, b1)),
                               "confidence": min(before["confidence"], quote["confidence"], token["confidence"]),
                               "line": token["line"]}]
                continue
        words.append(token)
    return words


def _words(tokens, left, top, scale, languages=DEFAULT_LANGUAGES):
    groups = set().union(*(LANGUAGE_GROUPS[language] for language in languages))
    if "latin" in groups:
        tokens = _join_apostrophes(tokens)
    for token in tokens:
        text = normalize("NFKC", token["text"].strip())
        syllables = list(SYLLABLE.finditer(text))
        x0, y0, x1, y1 = token["bounds"]
        if not syllables or x0 >= x1 or y0 >= y1:
            continue
        confidence = token["confidence"]
        if len(syllables) == 1:
            syllable = syllables[0]
            if syllable.lastgroup in groups:
                box = (left + x0, top + y0, left + x1, top + y1)
                yield Word(syllable.group(), tuple(round(value * scale) for value in box), confidence)
            continue
        # A shared OCR box only provides estimated positions for its individual syllables.
        positions = [0]
        for character in text:
            positions.append(positions[-1] + (2 if east_asian_width(character) in "FW" else 1))
        width = (x1 - x0) / positions[-1]
        for syllable in syllables:
            if syllable.lastgroup in groups:
                box = (left + x0 + positions[syllable.start()] * width, top + y0,
                       left + x0 + positions[syllable.end()] * width, top + y1)
                yield Word(syllable.group(), tuple(round(value * scale) for value in box), min(confidence, .75))


def _read_staff(engine, raster, scale, page: LyricPage, row: StaffRow, stop, languages):
    left, top, right, bottom = row.bounds
    height = bottom - top
    if row.index < len(page.rows):
        following = page.rows[row.index].bounds[1]
    else:
        following = raster.height * scale
    lower = min(following - height * .20, bottom + height * 2.0)
    crop = (max(0, floor((left - height * .25) / scale)), max(0, floor((bottom + height * .12) / scale)),
            min(raster.width, ceil((right + height * .25) / scale)), min(raster.height, ceil(lower / scale)))
    if crop[2] - crop[0] < 20 or crop[3] - crop[1] < 18 or stop():
        return []
    words = [word for word in _words(engine.recognize(raster.crop(crop)), crop[0], crop[1], scale, languages)
             if word.confidence >= .60]
    lines = []
    for word in sorted(words, key=lambda item: item.y):
        if not lines or abs(word.y - lines[-1][0].y) > height * .43:
            lines.append([])
        lines[-1].append(word)
    return lines


def _align(page, row, verse, words):
    words = sorted(words, key=lambda word: word.x)
    proposals = []
    anchors = (row.lyric_anchor(word.x) for word in words)
    selected = [anchor.offset if anchor is not None else None for anchor in anchors]
    counts = Counter(selected)
    last_offset = -1
    for word, offset in zip(words, selected, strict=True):
        if offset is not None and offset > last_offset and counts[offset] == 1:
            status = "draft" if word.confidence >= .83 else "review"
            last_offset = offset
        else:
            status = "unassigned"
            offset = None
        proposals.append(LyricEntry(page.number, row.index, verse, word.text,
                                    note_offset=offset, bounds=word.bounds,
                                    confidence=word.confidence, status=status))
    return proposals


def scan_page(engine, raster, scale, page: LyricPage, *, only_row=None, stop=lambda: False,
              languages=DEFAULT_LANGUAGES) -> list[LyricEntry]:
    if page.error:
        raise ValueError(page.error)
    rows = [row for row in page.rows if row.notes and (only_row is None or row.index == only_row)]
    if not rows:
        raise ValueError("此扫描范围没有可挂接的音符")
    proposals = []
    for row in rows:
        if stop():
            break
        lines = _read_staff(engine, raster, scale, page, row, stop, languages)
        for verse, words in enumerate(lines, start=1):
            proposals.extend(_align(page, row, verse, words))
    return proposals
