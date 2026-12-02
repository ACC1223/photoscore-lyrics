"""Fill per-note lyrics in PhotoScore's partwise MusicXML export."""

from collections import defaultdict
from dataclasses import dataclass
from xml.dom import Node, minidom


@dataclass(frozen=True)
class ChordLyrics:
    data: bytes
    added: int
    conflicts: int


def _children(element, name=None):
    return (child for child in element.childNodes
            if child.nodeType == Node.ELEMENT_NODE and child.namespaceURI == element.namespaceURI
            and (name is None or child.localName == name))


def _chords(measure):
    chord = []
    for element in _children(measure):
        if element.localName == "note" and next(_children(element, "pitch"), None) is not None:
            if chord and next(_children(element, "chord"), None) is not None:
                chord.append(element)
                continue
            if len(chord) > 1:
                yield chord
            chord = [element] if next(_children(element, "chord"), None) is None else []
        elif element.localName in {"note", "backup", "forward"}:
            if len(chord) > 1:
                yield chord
            chord = []
    if len(chord) > 1:
        yield chord


def _fill_chord(chord):
    verses = defaultdict(list)
    for index, note in enumerate(chord):
        for lyric in _children(note, "lyric"):
            number = lyric.getAttribute("number")
            name = lyric.getAttribute("name")
            verse = ("name", name) if name and not number else ("number", number or "1")
            verses[verse].append((index, lyric))
    added = conflicts = 0
    for copies in verses.values():
        present = {index for index, _ in copies}
        payloads = {tuple(child.toxml() for child in _children(lyric)) for _, lyric in copies}
        if len(payloads) > 1 or len(present) != len(copies):
            conflicts += 1
            continue
        for index, note in enumerate(chord):
            if index in present:
                continue
            lyric = copies[0][1].cloneNode(deep=True)
            if lyric.hasAttribute("id"):
                lyric.removeAttribute("id")
            # Retain a single engraved syllable while associating the text with every pitch.
            lyric.setAttribute("print-object", "no")
            following = next((child for child in _children(note) if child.localName in {"play", "listen"}), None)
            note.insertBefore(lyric, following)
            added += 1
    return added, conflicts


def fill_chord_lyrics(data: bytes) -> ChordLyrics:
    with minidom.parseString(data) as document:
        root = document.documentElement
        if root.localName != "score-partwise":
            raise ValueError("请选择 PhotoScore 导出的分谱式 MusicXML 文件")
        added = conflicts = 0
        for part in _children(root, "part"):
            for measure in _children(part, "measure"):
                for chord in _chords(measure):
                    count, skipped = _fill_chord(chord)
                    added += count
                    conflicts += skipped
        if not added:
            return ChordLyrics(data, added, conflicts)
        # MusicXML 3.0 introduced print-object on lyric elements.
        if root.getAttribute("version") in {"", "1.0", "1.1", "2.0"}:
            root.setAttribute("version", "3.0")
            if document.doctype:
                document.doctype.publicId = "-//Recordare//DTD MusicXML 3.0 Partwise//EN"
                document.doctype.systemId = "http://www.musicxml.org/dtds/partwise.dtd"
        result = document.toxml(encoding="utf-8", standalone=document.standalone)
    return ChordLyrics(result, added, conflicts)
