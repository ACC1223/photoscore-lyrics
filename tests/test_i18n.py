from pathlib import Path
from string import Formatter
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from photoscore_lyrics import i18n
from photoscore_lyrics.ocr_client import service_url


class InterfaceLanguageTests(TestCase):
    def test_saved_language_and_startup_overrides(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            settings = Path(directory) / "config" / "settings.json"
            with patch.object(i18n, "settings_path", return_value=settings):
                self.assertEqual(i18n.startup_language(), "zh")
                i18n.save_language("en")
                self.assertEqual(i18n.startup_language(), "en")
                with patch.dict("os.environ", {"PHOTOSCORE_LYRICS_LANGUAGE": "zh"}):
                    self.assertEqual(i18n.startup_language(), "zh")
                    self.assertEqual(i18n.startup_language("en"), "en")
                self.assertEqual(i18n.saved_language(), "en")
                settings.write_text('{"language": ["en"]}', encoding="utf-8")
                self.assertEqual(i18n.saved_language(), "zh")
                settings.write_text("{", encoding="utf-8")
                self.assertEqual(i18n.saved_language(), "zh")

    def test_english_formats_labels_and_client_errors(self):
        with patch.object(i18n, "_language", "en"):
            self.assertEqual(i18n.gettext("第 {page} 页", page=17), "Page 17")
            self.assertEqual(i18n.gettext("保存工程…"), "Save Project…")
            with self.assertRaisesRegex(ValueError, "Enter an HTTP or HTTPS OCR service address"):
                service_url("invalid-address")
        self.assertEqual(i18n.gettext("第 {page} 页", page=17), "第 17 页")

    def test_translations_preserve_format_fields(self):
        formatter = Formatter()
        for original, translated in i18n.ENGLISH.items():
            with self.subTest(original=original):
                source_fields = {field for _, field, _, _ in formatter.parse(original) if field is not None}
                translated_fields = {field for _, field, _, _ in formatter.parse(translated) if field is not None}
                self.assertEqual(source_fields, translated_fields)
