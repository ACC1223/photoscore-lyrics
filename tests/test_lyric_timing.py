from dataclasses import replace
from fractions import Fraction as Q
from types import SimpleNamespace
from unittest import TestCase

from photoscore_lyrics.lyric_project import LyricEntry
from photoscore_lyrics.lyric_timing import TimedNote, Timeline, _match_event_positions, copy_across_voices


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
