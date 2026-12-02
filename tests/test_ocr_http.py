from importlib.util import find_spec
from io import BytesIO
import socket
from threading import Thread
from time import monotonic, sleep
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from photoscore_lyrics.ocr_client import OcrClient, service_url
from photoscore_lyrics.ocr_server import create_app


class ClientUrlTests(TestCase):
    def test_base_url_can_have_a_path_but_no_credentials_or_query(self):
        self.assertEqual(service_url(" https://example.com/ocr/ "), "https://example.com/ocr")
        for url in ("file:///tmp/ocr", "http://user:password@example.com", "http://localhost:0", "http://localhost/?x=1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                service_url(url)


@skipUnless(find_spec("fastapi") and find_spec("uvicorn"), "Install the HTTP server dependencies")
class OcrHttpTests(TestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn

        class Recognizer:
            def recognize(self, image):
                width, height = image.size
                return [{"text": "春", "bounds": [0, 0, width // 2, height], "confidence": .97, "line": 0},
                        {"text": "La", "bounds": [width // 2, 0, width, height], "confidence": .98, "line": 0}]

        cls.listener = socket.socket()
        cls.addClassCleanup(cls.listener.close)
        cls.listener.bind(("127.0.0.1", 0))
        cls.url = "http://127.0.0.1:" + str(cls.listener.getsockname()[1])
        app = create_app(Recognizer(), "test-token")
        cls.server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=cls.server.run, kwargs={"sockets": [cls.listener]}, daemon=True)
        thread.start()

        def shutdown():
            cls.server.should_exit = True
            thread.join(5)

        cls.addClassCleanup(shutdown)
        deadline = monotonic() + 5
        while not cls.server.started and thread.is_alive() and monotonic() < deadline:
            sleep(.02)
        if not cls.server.started:
            raise RuntimeError("The test OCR service did not start")

    def test_client_health_and_mixed_lyric_coordinates(self):
        client = OcrClient(self.url, "test-token", timeout=5)
        client.check()
        words = client.recognize(Image.new("L", (32, 16), "white"))
        self.assertEqual([(word["text"], word["bounds"], word["line"]) for word in words],
                         [("春", [0, 0, 16, 16], 0), ("La", [16, 0, 32, 16], 0)])

    def test_ocr_requires_token_when_configured(self):
        client = OcrClient(self.url, timeout=5)
        client.check()
        with self.assertRaisesRegex(ValueError, "HTTP 401"):
            client.recognize(Image.new("L", (32, 16), "white"))

    def test_invalid_or_excessive_images_are_rejected(self):
        png = BytesIO()
        Image.new("L", (32, 16), "white").save(png, format="PNG")
        payload = png.getvalue()
        for body, mime, code in ((b"x", "text/plain", 415), (b"bad png", "image/png", 422),
                                 (payload + bytes(100), "image/png", 413)):
            with self.subTest(code=code), patch("photoscore_lyrics.ocr_server.MAX_PNG_BYTES", 100):
                request = Request(self.url + "/v1/ocr", data=body,
                                  headers={"Content-Type": mime, "Authorization": "Bearer test-token"})
                with self.assertRaises(HTTPError) as result:
                    urlopen(request, timeout=5)
                self.assertEqual(result.exception.code, code)
                result.exception.close()
