from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from PIL import Image

from photoscore_lyrics.pdf_source import read_pdf_page


@skipUnless(find_spec("pypdfium2"), "Install the desktop PDF renderer")
class PdfSourceTests(TestCase):
    def test_renders_selected_page_at_300_dpi_into_a_standalone_image(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "source.pdf"
            first = Image.new("RGB", (72, 72), "white")
            second = Image.new("RGB", (72, 144), "black")
            first.save(path, resolution=72, save_all=True, append_images=[second])
            image, count = read_pdf_page(path, 2)
            with self.assertRaisesRegex(ValueError, "1 到 2"):
                read_pdf_page(path, 3)
        self.assertEqual((image.size, image.mode, count), ((300, 600), "L", 2))
        self.assertEqual(image.getpixel((150, 300)), 0)
