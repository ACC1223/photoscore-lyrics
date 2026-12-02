from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase

from photoscore_lyrics.native_opt import (BACKUP_PREFIX, MANUSCRIPT_PREFIX, SCORE_SIGNATURE, NativeLyric, NativeScoreEvent,
                         decode_opt_lyric, encode_opt_lyric, inspect_opt, iter_opt_events, read_opt_tracks)


class NativeScoreTests(TestCase):
    def test_backup_and_manuscript_use_different_body_offsets(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "score.opt"
            for prefix, preamble, kind in ((BACKUP_PREFIX, bytes(range(13)), "backup"),
                                          (MANUSCRIPT_PREFIX, b"", "manuscript")):
                header = prefix + SCORE_SIGNATURE + bytes([5]) + preamble
                path.write_bytes(header + pack("<HH", 1050, 1485) + b"remaining-body")
                result = inspect_opt(path)
                self.assertEqual((result.file_kind, result.version, result.body_offset), (kind, 5, len(header)))
                self.assertEqual(result.page_extent_internal, (2100, 2970))
                self.assertEqual(result.body_size, 18)

    def test_truncated_backup_and_unknown_revision(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "score.opt"
            path.write_bytes(BACKUP_PREFIX + SCORE_SIGNATURE + bytes([5]) + bytes(12))
            with self.assertRaisesRegex(ValueError, "Truncated"):
                inspect_opt(path)
            path.write_bytes(SCORE_SIGNATURE + bytes([99]))
            with self.assertRaisesRegex(ValueError, "99"):
                inspect_opt(path)

    def test_track_names_and_event_lengths(self):
        header = SCORE_SIGNATURE + bytes([5]) + pack("<HHBHB", 1050, 1485, 30, 345, 1)
        names = "唱\0声\0".encode("utf-16-le")
        events = bytes.fromhex("80 09 00 0c 3f 00 12 00 80 86 01 02 03 04 0e 01 02 03 04 af 04 00 00 00 25 66")
        data = header + b"\x00\x00\x40" + names + pack("<I", len(events)) + events + b"remaining-body"
        track, = read_opt_tracks(data)
        self.assertEqual((track.name, track.abbreviation), ("唱", "声"))
        decoded = list(iter_opt_events(data, track))
        self.assertEqual([len(event.data) for event in decoded], [1, 2, 6, 5, 5, 7])
        self.assertEqual(b"".join(event.data for event in decoded), events)

    def test_event_length_stops_at_track_boundary(self):
        data = (SCORE_SIGNATURE + bytes([5]) + pack("<HHBHB", 1050, 1485, 30, 345, 1)
                + bytes(7) + pack("<I", 4) + b"\xaf\x02\x00\x00" + b"next-track")
        track, = read_opt_tracks(data)
        with self.assertRaisesRegex(ValueError, "Truncated native event"):
            list(iter_opt_events(data, track))

    def test_v5_lyric_uses_utf16_with_two_displacement_bytes(self):
        lyric = NativeLyric("春風", -17, 8)
        raw = bytes.fromhex("0f 06 00 91 08 25 66 a8 98")
        self.assertEqual(encode_opt_lyric(lyric), raw)
        self.assertEqual(decode_opt_lyric(NativeScoreEvent(7, raw)), lyric)

    def test_lyric_rejects_invalid_text_and_length(self):
        for text in ("", "春\0風", "春\x7f風", "山" * 256):
            with self.assertRaises(ValueError):
                encode_opt_lyric(NativeLyric(text, 0, 0))
        with self.assertRaises(ValueError):
            encode_opt_lyric(NativeLyric("山", 128, 0))
        with self.assertRaisesRegex(ValueError, "Invalid native lyric length"):
            decode_opt_lyric(NativeScoreEvent(0, bytes.fromhex("0f 08 00 00 00 25 66")))
