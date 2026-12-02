from unittest import TestCase
from xml.etree import ElementTree as ET

from photoscore_lyrics.chord_lyrics import fill_chord_lyrics


def score(*items):
    return ("<?xml version='1.0' encoding='UTF-8' standalone='no'?>"
            "<!DOCTYPE score-partwise PUBLIC '-//Recordare//DTD MusicXML 2.0 Partwise//EN' 'partwise.dtd'>"
            "<score-partwise version='2.0'><part id='P1'><measure number='1'>"
            + "".join(items) + "</measure></part></score-partwise>").encode("utf-8")


class ChordLyricsTests(TestCase):
    def test_fills_each_pitch_without_touching_a_separate_voice(self):
        source = score(
            '<note><pitch/><duration>4</duration><voice>1</voice><staff>1</staff>'
            '<lyric number="1" id="first"><text>春</text></lyric></note>',
            '<note><chord/><pitch/><duration>3</duration><voice>1</voice><staff>2</staff>'
            '<lyric number="2"><text>秋</text><extend/></lyric><play/></note>',
            '<note><chord/><pitch/><duration>4</duration><voice>1</voice><staff>1</staff></note>',
            '<backup><duration>4</duration></backup>',
            '<note><pitch/><duration>4</duration><voice>2</voice></note>',
        )
        result = fill_chord_lyrics(source)
        self.assertEqual((result.added, result.conflicts), (4, 0))
        self.assertIn(b"-//Recordare//DTD MusicXML 3.0 Partwise//EN", result.data)
        root = ET.fromstring(result.data)
        self.assertEqual(root.get("version"), "3.0")
        notes = root.findall("./part/measure/note")
        for index, note in enumerate(notes[:3]):
            lyrics = {lyric.get("number"): lyric for lyric in note.findall("lyric")}
            self.assertEqual(lyrics["1"].findtext("text"), "春")
            self.assertEqual(lyrics["2"].findtext("text"), "秋")
            self.assertIsNotNone(lyrics["2"].find("extend"))
            self.assertEqual(lyrics["1"].get("id"), "first" if index == 0 else None)
            self.assertEqual(lyrics["1"].get("print-object"), None if index == 0 else "no")
            self.assertEqual(lyrics["2"].get("print-object"), None if index == 1 else "no")
        self.assertEqual(notes[1][-1].tag, "play")
        self.assertIsNone(notes[3].find("lyric"))
        repeated = fill_chord_lyrics(result.data)
        self.assertEqual((repeated.data, repeated.added, repeated.conflicts), (result.data, 0, 0))

    def test_conflicting_lyrics_remain_unassigned_on_the_other_chord_pitch(self):
        source = score(
            '<note><pitch/><lyric number="1"><text>春</text></lyric></note>',
            '<note><chord/><pitch/><lyric number="1"><text>秋</text></lyric></note>',
            '<note><chord/><pitch/></note>',
        )
        result = fill_chord_lyrics(source)
        self.assertEqual((result.data, result.added, result.conflicts), (source, 0, 1))
