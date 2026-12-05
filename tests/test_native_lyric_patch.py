from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from photoscore_lyrics.lyric_project import LyricEntry, LyricNote, LyricProject, StaffRow
from photoscore_lyrics.native_lyric_patch import (BOX, PAGE_HEADER, LyricAttachment, PageLayout, PageStaff,
                                 _match_page_staves, _page_layout, _pages, build_lyric_copy)
from photoscore_lyrics.native_opt import (LYRIC_OPCODE, MANUSCRIPT_PREFIX, SCORE_SIGNATURE, decode_opt_lyric,
                         iter_opt_events, read_opt_tracks)
from photoscore_lyrics.plan_opt_lyrics import plan_lyrics


def saved_score(*, chord=False, dpi=400, scan_offset=(0, 0)):
    header = MANUSCRIPT_PREFIX + SCORE_SIGNATURE + b"\x05" + pack("<HHBHB", 600, 900, 0, 0, 2)
    tracks = bytearray()
    first = "1c10000000121517" if chord else "0c1000000012"
    system = bytes.fromhex("8704000000") + pack("<H", round(630 * 63.5 / dpi))
    music = system + bytes.fromhex(f"{first} 0c1000000013 88 90")
    for name, stream in (("Base", b"\x88\x90"), ("Soprano", music)):
        tracks += bytes(3) + (name + "\0\0").encode("utf-16-le") + pack("<I", len(stream)) + stream
    geometry = pack("<16i", 150, 960, 630, 726, 0, 0, 5, *([0] * 9)) + bytes(10_240) + pack("<ii", -1, -1)
    boxes = pack("<12i", -100, -99, 630 + scan_offset[1], 726 + scan_offset[1], 185, 215, 643, 698 if chord else 665,
                 185 if chord else 285, 215 if chord else 315, 703 if chord else 662, 720 if chord else 684)
    trailer = pack("<IIii", 1200, 1800, *scan_offset)
    page = pack("<I", 0) + geometry + pack("<I", 3) + boxes + pack("<I", 2) + bytes(12) + trailer
    sections = pack("<IBIII", 1, 0x90, 1, 2, 1) + pack("<HHHII", 8, 0, dpi, 1, len(page))
    return header + tracks + sections + page


class NativeLyricPatchTests(TestCase):
    def test_translated_300_dpi_page_uses_scan_bounds_and_writes_original_box_coordinates(self):
        source = saved_score(dpi=300, scan_offset=(-100, 220))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "translated.opt"
            path.write_bytes(source)
            project = LyricProject(path, None)
            page, = project.pages
            row, = page.rows
            self.assertEqual(row.bounds, (50, 850, 860, 946))
            anchor = row.notes[0]
            self.assertEqual(anchor.bounds, (85, 863, 115, 885))
            self.assertEqual(page.note_at(100, 875, 0), anchor.offset)
            plan = plan_lyrics(source, {"page": 1, "lines": [
                {"words": [{"text": "春", "bounds": [92, 973, 108, 993]}]}]}, staff_row=1)
            self.assertEqual(plan["lyrics"], [{"page": 1, "note_offset": anchor.offset, "note_box_index": 1, "text": "春"}])
            project.entries = [LyricEntry(1, 1, 1, "春", anchor.offset)]
            output = project.opt_copy()
            result = path.with_name("result.opt")
            result.write_bytes(output)
            reopened = LyricProject(result, None).pages[0].rows[0].notes[0]
            self.assertEqual((reopened.bounds, reopened.text), (anchor.bounds, "春"))
        (position, end, secondary), = _pages(output, read_opt_tracks(output)[-1].event_end)
        layout = _page_layout(output[position + PAGE_HEADER.size:end], secondary)
        self.assertEqual(layout.scan_offset, (-100, 220))
        self.assertEqual(layout.boxes[2], (185, 235, 665, 665))

    def test_mixed_staff_geometry_does_not_hide_the_following_five_line_staff(self):
        def geometry(lines, top, bottom):
            return (pack("<16i", 50, 950, top, bottom, 0, 0, lines, *([0] * 9))
                    + bytes(2048 * lines) + pack("<ii", -1, -1))

        markers = b"".join(BOX.pack(-100, -99, top, bottom) for top, bottom in ((100, 100), (500, 580)))
        payload = (pack("<I", 0) + geometry(1, 100, 100) + geometry(5, 250, 330) + geometry(5, 500, 580)
                   + pack("<I", 2) + markers + pack("<I", 7) + bytes(8) + pack("<IIii", 1000, 800, 0, 0))
        layout = _page_layout(payload, 7)
        self.assertEqual([(row.line_count, row.box_range) for row in layout.staves],
                         [(1, (0, 1)), (5, None), (5, (1, 2))])

    def test_common_stream_origin_requires_exact_counts_on_the_whole_page(self):
        source = saved_score()
        track = read_opt_tracks(source)[1]
        system = bytes.fromhex("8704000000")
        music = (system + pack("<H", 150) + bytes.fromhex("0c1000000012")
                 + system + pack("<H", 210) + bytes.fromhex("0c1000000013 88 90"))
        source = source[:track.length_offset] + pack("<I", len(music)) + music + source[track.event_end:]
        tracks = read_opt_tracks(source)
        first = PageStaff((150, 630, 960, 726), 5, (0, 2))
        second_bounds = (150, 1008, 960, 1100)
        for end, should_match in ((4, True), (5, False)):
            with self.subTest(end=end):
                layout = PageLayout(0, (), b"", (first, PageStaff(second_bounds, 5, (2, end))), (0, 0))
                matches = _match_page_staves(source, tracks, 1, layout, 400)
                if should_match:
                    self.assertEqual([events[-1].data[-1] for _, events in matches], [0x12, 0x13])
                else:
                    self.assertEqual(matches, [None, None])

    def test_each_chord_head_selects_one_shared_native_lyric(self):
        with TemporaryDirectory() as directory:
            original = Path(directory) / "chord.opt"
            original.write_bytes(saved_score(chord=True))
            project = LyricProject(original, None)
            page = project.pages[0]
            chord, next_note = page.rows[0].notes
            self.assertEqual(chord.notehead_count, 3)
            for y in (645, 672, 696):
                self.assertEqual(page.note_at(200, y, 9), chord.offset)
            self.assertEqual(page.note_at(200, 707, 9), next_note.offset)
            project.entries = [LyricEntry(1, 1, 1, "春", chord.offset),
                               LyricEntry(1, 1, 1, "风", next_note.offset)]
            data = project.opt_copy()
        events = list(iter_opt_events(data, read_opt_tracks(data)[1]))
        self.assertEqual(events[1].data.hex(), "1c10000000121517")
        self.assertEqual([event.opcode for event in events[1:5]], [0x1c, LYRIC_OPCODE, 0x0c, LYRIC_OPCODE])
        self.assertEqual([decode_opt_lyric(events[i]).text for i in (2, 4)], ["春", "风"])

    def test_ocr_aligns_after_pitched_records(self):
        source = saved_score()
        recognition = {
            "page": 1,
            "render_dpi": 200,
            "lines": [{"words": [{"text": "春", "bounds": [90, 375, 110, 395]}]},
                      {"words": [{"text": "风", "bounds": [140, 376, 160, 396]}]}],
        }
        plan = plan_lyrics(source, recognition, staff_row=1)
        attachments = tuple(LyricAttachment(**item) for item in plan["lyrics"])
        output = build_lyric_copy(source, attachments)
        notes = list(iter_opt_events(output, read_opt_tracks(output)[1]))
        self.assertEqual([event.opcode for event in notes], [0x87, 0x0c, LYRIC_OPCODE, 0x0c, LYRIC_OPCODE, 0x88, 0x90])
        self.assertEqual([decode_opt_lyric(notes[index]).text for index in (2, 4)], ["春", "风"])
        self.assertEqual(len(output) - len(source), 54)

    def test_inconsistent_event_and_page_box_are_rejected(self):
        source = saved_score()
        events = list(iter_opt_events(source, read_opt_tracks(source)[1]))
        with self.assertRaisesRegex(ValueError, "does not match the target note"):
            build_lyric_copy(source, (LyricAttachment(1, events[1].offset, 2, "春"),))

    def test_existing_lyric_can_be_replaced_and_removed(self):
        source = saved_score()
        events = list(iter_opt_events(source, read_opt_tracks(source)[1]))
        original = (LyricAttachment(1, events[1].offset, 1, "春"),)
        added = build_lyric_copy(source, original)
        replacement = (LyricAttachment(1, events[1].offset, 1, "秋风"),)
        edited = build_lyric_copy(added, replacement, update_existing=True)
        lyric = list(iter_opt_events(edited, read_opt_tracks(edited)[1]))[2]
        self.assertEqual(decode_opt_lyric(lyric).text, "秋风")
        removed = build_lyric_copy(edited, (LyricAttachment(1, events[1].offset, 1, ""),), update_existing=True)
        self.assertEqual(removed, source)

    def test_legacy_checked_text_without_anchor_remains_in_review(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "saved.opt"
            original.write_bytes(saved_score())
            project = LyricProject(original, None)
            project.entries = [LyricEntry(1, 1, 1, "春", bounds=(185, 738, 215, 766), status="manual"),
                               LyricEntry(1, 1, 1, "风", bounds=(285, 738, 315, 766), status="review")]
            path = folder / "saved.lyrics.json"
            project.save(path)
            loaded = LyricProject.open(path)
            for entry in loaded.entries:
                self.assertEqual(entry.status, "unassigned")
                self.assertTrue(entry.needs_anchor)
                self.assertFalse(entry.needs_review)
            self.assertEqual(loaded.opt_copy(), original.read_bytes())
            self.assertEqual(loaded.suggest_anchor(loaded.entries[0]), next(iter(loaded.notes)))

    def test_ambiguous_shared_position_can_be_resolved_by_voice(self):
        first = LyricNote(100, 1, 1, (185, 650, 215, 674), None)
        second = LyricNote(108, 2, 2, (185, 677, 215, 701), None)
        row = StaffRow(1, 1, "Soprano", (150, 630, 960, 726), (first, second))
        project = SimpleNamespace(pages=(SimpleNamespace(rows=(row,)),), entries=[])
        entry = LyricEntry(1, 1, 1, "春", bounds=(185, 738, 215, 766), status="unassigned")
        self.assertIsNone(LyricProject.suggest_anchor(project, entry))
        self.assertEqual(LyricProject.suggest_anchor(project, entry, voice=2), 108)

    def test_rescan_replaces_manual_scope_and_restores_source_lyrics(self):
        source = saved_score()
        first = list(iter_opt_events(source, read_opt_tracks(source)[1]))[1]
        source = build_lyric_copy(source, (LyricAttachment(1, first.offset, 1, "原"),))
        with TemporaryDirectory() as directory:
            original = Path(directory) / "score.opt"
            original.write_bytes(source)
            project = LyricProject(original, None)
            old = project.entries[0]
            first, second = project.pages[0].rows[0].notes
            other_row = LyricEntry(1, 2, 1, "外")
            other_page = LyricEntry(2, 1, 1, "外")
            project.entries = [LyricEntry(1, 1, 1, "", first.offset, status="deleted"),
                               LyricEntry(1, 1, 1, "改", second.offset),
                               LyricEntry(1, 1, 2, "增", second.offset),
                               LyricEntry(1, 1, 1, "缺", status="unassigned"),
                               other_row, other_page]
            new = LyricEntry(1, 1, 1, "新", second.offset, status="draft")
            project.replace_page_scan(1, [LyricEntry(1, 1, 1, "初", first.offset, status="draft"), new], only_row=1)
            self.assertEqual(project.entries, [other_row, other_page, old, new])
            project.replace_page_scan(1, [])
            self.assertEqual(project.entries, [other_page, old])

    def test_rescan_keep_preserves_old_text_and_deletions_and_fills_a_gap(self):
        with TemporaryDirectory() as directory:
            original = Path(directory) / "score.opt"
            original.write_bytes(saved_score())
            project = LyricProject(original, None)
            first, second = project.pages[0].rows[0].notes
            original_entries = [
                LyricEntry(1, 1, 1, "改", first.offset),
                LyricEntry(1, 1, 1, "", bounds=(225, 720, 245, 750), status="deleted"),
            ]
            project.entries = original_entries.copy()
            new = LyricEntry(1, 1, 1, "La", second.offset, status="draft")
            project.replace_page_scan(1, [LyricEntry(1, 1, 1, "春", first.offset, status="draft"),
                                          LyricEntry(1, 1, 1, "风", bounds=(224, 719, 245, 750), status="unassigned"),
                                          new], keep_existing=True)
            self.assertEqual(project.entries, [*original_entries, new])
            project.scan_languages = ("zh", "en")
            location = Path(directory) / "mixed.lyrics.json"
            project.save(location)
            reloaded = LyricProject.open(location)
            self.assertEqual(reloaded.scan_languages, ("zh", "en"))
            self.assertEqual(reloaded.entries, [*original_entries, new])


    def test_rescan_keep_reassesses_only_the_same_text_and_anchor(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.opt"
            path.write_bytes(saved_score())
            project = LyricProject(path, None)
            first, second = project.pages[0].rows[0].notes
            old = LyricEntry(1, 1, 1, "きょ", first.offset, confidence=.75, status="review")
            manual = LyricEntry(1, 1, 1, "う", second.offset, status="manual")
            project.entries = [old, manual]
            different = LyricEntry(1, 1, 1, "き", first.offset, confidence=.98, status="draft")
            same = LyricEntry(1, 1, 1, "きょ", first.offset, confidence=.98, status="draft")
            project.replace_page_scan(1, [different], keep_existing=True)
            self.assertEqual(project.entries, [old, manual])
            project.replace_page_scan(1, [same], keep_existing=True)
            self.assertEqual(project.entries, [same, manual])
