from unittest import TestCase

from photoscore_lyrics.lyric_project import LyricNote, LyricPage, StaffRow
from photoscore_lyrics.lyric_scan import Word, _align, _words


class LyricScanTests(TestCase):
    def test_mixed_lyrics_keep_latin_words_and_attach_to_the_same_line(self):
        text = ("春", "La", "風", "oh")
        tokens = [{"text": word, "bounds": (x - 12, 105, x + 12, 128), "confidence": .95}
                  for x, word in zip((100, 180, 260, 340), text, strict=True)]
        notes = tuple(LyricNote(i, i, 1, (x - 10, 30, x + 10, 48), None)
                      for i, x in enumerate((100, 180, 260, 340), start=1))
        row = StaffRow(1, 1, "Choir", (0, 0, 410, 80), notes)
        page = LyricPage(1, 0, 300, (row,))
        self.assertEqual([word.text for word in _words(tokens, 0, 0, 1)], ["春", "風"])
        self.assertEqual([word.text for word in _words(tokens, 0, 0, 1, ("en",))], ["La", "oh"])
        mixed = _align(page, row, 1, _words(tokens, 0, 0, 1, ("zh", "en")))
        self.assertEqual([(entry.text, entry.note_offset, entry.status) for entry in mixed],
                         [(word, i, "draft") for i, word in enumerate(text, start=1)])

    def test_splits_shared_boxes_and_keeps_english_apostrophes(self):
        chunks = [("don", (10, 5, 28, 18)), ("'", (28, 5, 32, 18)), ("t", (32, 5, 36, 18)),
                  ("doo-wah", (50, 5, 120, 18)), ("きょう", (130, 5, 175, 18))]
        tokens = [{"text": text, "bounds": box, "confidence": .96, "line": 1} for text, box in chunks]
        words = list(_words(tokens, 0, 0, 1, ("en", "ja")))
        self.assertEqual([word.text for word in words], ["don't", "doo", "wah", "きょ", "う"])
        self.assertEqual([word.confidence for word in words], [.96, .75, .75, .96, .96])
        self.assertEqual(words[0].bounds, (10, 5, 36, 18))
        self.assertLess(words[1].bounds[2], words[2].bounds[0])

    def test_japanese_shared_box_matches_notes_and_uses_its_review_threshold(self):
        notes = (LyricNote(12, 1, 1, (110, 30, 130, 48), None),
                 LyricNote(20, 2, 1, (140, 30, 160, 48), None))
        row = StaffRow(1, 1, "Choir", (0, 0, 400, 80), notes)
        page = LyricPage(1, 0, 300, (row,))
        for confidence, status in ((.75, "draft"), (.74, "review")):
            with self.subTest(confidence=confidence):
                token = {"text": "きょう", "bounds": (100, 105, 160, 128), "confidence": confidence}
                entries = _align(page, row, 1, _words([token], 0, 0, 1, ("ja",)))
                self.assertEqual([(entry.text, entry.note_offset, entry.status) for entry in entries],
                                 [("きょ", 12, status), ("う", 20, status)])

    def test_mixed_language_han_uses_japanese_threshold_only_with_kana_context(self):
        tokens = [{"text": text, "bounds": (x - 12, 105, x + 12, 128), "confidence": .80, "line": line}
                  for text, x, line in (("空", 100, 1), ("へ", 180, 1), ("春", 260, 2), ("La", 340, 1))]
        notes = tuple(LyricNote(i, i, 1, (x - 10, 30, x + 10, 48), None)
                      for i, x in enumerate((100, 180, 260, 340), start=1))
        row = StaffRow(1, 1, "Choir", (0, 0, 410, 80), notes)
        page = LyricPage(1, 0, 300, (row,))
        entries = _align(page, row, 1, _words(tokens, 0, 0, 1, ("zh", "ja", "en")))
        self.assertEqual([entry.status for entry in entries], ["draft", "draft", "review", "review"])

    def test_aligned_chord_is_used_as_one_anchor_when_a_single_note_is_close(self):
        chord = LyricNote(12, 1, 1, (84, 25, 116, 80), None, notehead_count=3)
        single = LyricNote(20, 2, 2, (98, 30, 120, 48), None)
        row = StaffRow(1, 1, "Choir", (0, 0, 400, 80), (chord, single))
        page = LyricPage(1, 0, 300, (row,))
        for confidence, status in ((.94, "draft"), (.76, "review")):
            with self.subTest(confidence=confidence):
                entry, = _align(page, row, 1, [Word("春", (97, 105, 119, 128), confidence)])
                self.assertEqual((entry.note_offset, entry.status), (chord.offset, status))
                self.assertFalse(entry.needs_anchor)
                self.assertEqual(entry.needs_review, status == "review")

    def test_two_independent_simultaneous_notes_are_unassigned(self):
        first = LyricNote(12, 1, 1, (86, 25, 114, 43), None)
        second = LyricNote(20, 2, 2, (86, 58, 114, 76), None)
        row = StaffRow(1, 1, "Choir", (0, 0, 400, 80), (first, second))
        page = LyricPage(1, 0, 300, (row,))
        entry, = _align(page, row, 1, [Word("か", (89, 105, 111, 128), .95, japanese=True)])
        self.assertEqual(entry.status, "unassigned")
        self.assertTrue(entry.needs_anchor)
        self.assertFalse(entry.needs_review)
