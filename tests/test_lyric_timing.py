from dataclasses import replace
from fractions import Fraction as Q
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from photoscore_lyrics.lyric_project import LyricEntry
from photoscore_lyrics.lyric_timing import TimedNote, Timeline, _match_event_positions, copy_across_voices, load_timeline
from photoscore_lyrics.native_opt import MANUSCRIPT_PREFIX, SCORE_SIGNATURE, read_opt_tracks


class LyricTimingTests(TestCase):
    def setUp(self):
        source = (TimedNote(1, Q(0), Q(1), offset=10), TimedNote(1, Q(1), Q(1), offset=20))
        target = (TimedNote(1, Q(0), Q(1, 2), offset=30), TimedNote(1, Q(1, 2), Q(1, 2), offset=40),
                  TimedNote(1, Q(1), Q(1), offset=50))
        self.timing = Timeline((Q(0), Q(2)), {(1, 1): source, (2, 1): target},
                               {note.offset: note for note in source + target}, {})
        self.project = SimpleNamespace(entries=[LyricEntry(1, 1, 2, "春", 10), LyricEntry(1, 1, 2, "风", 20)],
                                       notes={30: (1, 2, None), 40: (1, 2, None), 50: (1, 2, None)},
                                       pages=(SimpleNamespace(rows=(SimpleNamespace(track_index=1),
                                                                    SimpleNamespace(track_index=2))),))

    def test_copy_uses_two_eighths_as_one_syllable_and_keeps_next_beat(self):
        result = copy_across_voices(self.project, self.timing, (1, 1), (2, 1), 2)
        self.assertEqual(result.conflicts, ())
        self.assertEqual([(entry.text, entry.note_offset, entry.through_offset) for entry in result.entries],
                         [("春", 30, 40), ("风", 50, None)])

    def test_current_page_includes_every_source_row_and_excludes_other_pages(self):
        self.project.entries[1] = replace(self.project.entries[1], row=3)
        result = copy_across_voices(self.project, self.timing, (1, 1), (2, 1), 2, page=1)
        self.assertEqual([entry.text for entry in result.entries], ["春", "风"])
        self.project.entries[1] = replace(self.project.entries[1], page=2)
        result = copy_across_voices(self.project, self.timing, (1, 1), (2, 1), 2, page=1)
        self.assertEqual([entry.text for entry in result.entries], ["春"])

    def test_conflict_does_not_shift_other_lyrics(self):
        self.project.entries.append(LyricEntry(1, 2, 2, "旧", 40))
        result = copy_across_voices(self.project, self.timing, (1, 1), (2, 1), 2)
        self.assertEqual(len(result.conflicts), 1)
        self.assertEqual([(entry.text, entry.note_offset) for entry in result.entries], [("风", 50)])

    def test_an_omission_amid_identical_durations_leaves_only_that_run_unmatched(self):
        self.assertEqual(_match_event_positions([1, 2, 2, 2, 3, 4], [1, 2, 2, 3, 4]), ((0, 0), (4, 3), (5, 4)))

    def test_loads_merged_piano_and_keeps_crossed_notes_in_their_opt_voice(self):
        def staff(name, events):
            return bytes(3) + (name + "\0\0").encode("utf-16-le") + pack("<I", len(events)) + events

        quarter = bytes.fromhex("0c140000000e")
        second_voice = bytes.fromhex("0c140000080e")
        crossed = bytes.fromhex("0c140800000e")
        data = (MANUSCRIPT_PREFIX + SCORE_SIGNATURE + b"\x05" + pack("<HHBHB", 100, 100, 0, 0, 4)
                + staff("Base", b"") + staff("Piano", quarter + second_voice)
                + staff("Piano", crossed) + staff("Alto", quarter))
        tracks = read_opt_tracks(data)

        def note(voice):
            return ("<note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration>"
                    f"<voice>{voice}</voice><type>quarter</type><staff>1</staff></note>")

        backup = "<backup><duration>2</duration></backup>"
        xml = f"""<score-partwise><part-list>
          <score-part id="P1"><part-name>Piano</part-name></score-part>
          <score-part id="P2"><part-name>Alto</part-name></score-part></part-list>
          <part id="P1"><measure number="1"><attributes><divisions>2</divisions><staves>2</staves></attributes>
            {note(1)}{backup}{note(2)}{backup}{note(3)}</measure></part>
          <part id="P2"><measure number="1"><attributes><divisions>2</divisions></attributes>
            {note(1)}</measure></part></score-partwise>"""
        source = tracks[2].event_start
        target = tracks[3].event_start
        project = SimpleNamespace(data=data, entries=[LyricEntry(1, 2, 1, "灯", source)],
                                  notes={target: (1, 3, None)})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "score.musicxml"
            path.write_text(xml, encoding="utf-8")
            timing = load_timeline(project, path)
            path.write_text(xml.replace("<staves>2</staves>", ""), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "MusicXML 有 2 条谱表，OPT 有 3 条谱表"):
                load_timeline(project, path)

        self.assertEqual(timing.staff_count, 3)
        self.assertEqual(timing.issues, {})
        self.assertEqual([n.offset for n in timing.voices[1, 2]], [tracks[1].event_start + len(quarter)])
        self.assertEqual([n.offset for n in timing.voices[2, 1]], [source])
        result = copy_across_voices(project, timing, (2, 1), (3, 1), 1)
        self.assertEqual(result.entries, (LyricEntry(1, 3, 1, "灯", target),))
        self.assertEqual(result.conflicts, ())
