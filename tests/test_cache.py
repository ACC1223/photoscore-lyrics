from pathlib import Path
from struct import pack, pack_into
from tempfile import TemporaryDirectory
from unittest import TestCase

from photoscore_lyrics.cache import FormatError, INDEX_MAGIC, SCAN_MAGIC, read_index, read_scan, read_staves


class CacheTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_unicode_title_with_empty_index_slot(self):
        records = bytearray(819 * 2)
        title = "混合譜表🎵".encode("utf-16-le")
        pack_into("<I", records, 4, 0xE7)
        records[8:8 + len(title)] = title
        (self.root / "!Index").write_bytes(INDEX_MAGIC + pack("<BI", 5, 2) + records + bytes(4))

        page, = read_index(self.root)

        self.assertEqual(page.name, "混合譜表🎵")
        self.assertEqual(page.scan_path, self.root / "Dir0007" / "Scan00e7")

    def test_scan_runs_and_little_endian_pixel_order(self):
        data = bytearray(68)
        pack_into("<II", data, 32, 0, 2)
        data[60], data[64] = 0x81, 0x02
        compressed = SCAN_MAGIC + pack("<I", len(data)) + bytes((0, 32, 36, 0)) + data[32:]
        path = self.root / "Scan0000"
        path.write_bytes(compressed)

        image = read_scan(path)

        self.assertEqual(image.size, (32, 2))
        ink = [(x, y) for x in range(32) for y in range(2) if image.getpixel((x, y)) == 0]
        self.assertEqual(ink, [(0, 0), (1, 1), (7, 0)])

        for invalid in (compressed[:-1], compressed + bytes((1, 12)), compressed + bytes((9,))):
            with self.subTest(size=len(invalid)), self.assertRaises(FormatError):
                path.write_bytes(invalid)
                read_scan(path)

    def test_v6_records_can_mix_single_and_five_line_staves(self):
        records = bytearray()
        for size, lines, top in ((10312, 5, 10), (2120, 1, 31), (10312, 5, 52)):
            record = bytearray(size)
            pack_into("<iiii8xi", record, 0, 1, 20, top, top + lines - 1, lines)
            records.extend(record)
        path = self.root / "Data0000"
        path.write_bytes(bytes((3, 6, 0, 0)) + records + bytes(24))

        staves = read_staves(path)

        self.assertEqual([(staff.lines, staff.top) for staff in staves], [(5, 10), (1, 31), (5, 52)])
