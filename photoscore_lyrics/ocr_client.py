"""Submit a staff crop to the separately deployed OCR service."""

from io import BytesIO
import json
from math import isfinite
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .i18n import gettext
from .ocr_protocol import MAX_JSON_BYTES, MAX_PNG_BYTES, OCR_PROTOCOL

AUDIVERIS_HEALTH = re.compile(r"ok\s+\S+\s+\S+\s+lyrics=\S+")
AUDIVERIS_SCRIPTS = {
    "zh": ("kanji",),
    "en": ("latin", "hyphen"),
    "ja": ("kanji", "hiragana", "katakana"),
}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def service_url(value: str) -> str:
    try:
        url = urlsplit(value.strip())
        if (url.scheme in {"http", "https"} and url.hostname and url.port != 0 and url.username is None
                and not url.query and not url.fragment and not any(char.isspace() for char in url.netloc)):
            return url.geturl().rstrip("/")
    except ValueError:
        pass
    raise ValueError(gettext("请输入 OCR 服务的 HTTP 或 HTTPS 地址，例如 http://127.0.0.1:8872"))


class OcrClient:
    def __init__(self, url: str, token: str | None = None, timeout: float = 120, *,
                 languages=("zh", "en", "ja")):
        self.url = service_url(url)
        self.token = token
        self.timeout = timeout
        self.opener = build_opener(_NoRedirect())
        self.backend = None
        scripts = dict.fromkeys(script for language in languages for script in AUDIVERIS_SCRIPTS[language])
        self.audiveris_query = urlencode({"model": "lyrics", "scripts": ",".join((*scripts, "punct"))})

    def _request(self, endpoint, data=None, *, accept="application/json"):
        headers = {"Accept": accept}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if data is not None:
            headers["Content-Type"] = "image/png"
        request = Request(self.url + endpoint, data=data, headers=headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_JSON_BYTES + 1)
            if len(raw) > MAX_JSON_BYTES:
                raise ValueError(gettext("OCR 服务响应过大"))
            return raw.decode("utf-8")
        except HTTPError as error:
            error.close()
            raise ValueError(gettext("OCR 服务请求失败（HTTP {code}），请检查服务日志和连接设置", code=error.code)) from error
        except (URLError, TimeoutError, OSError) as error:
            raise ValueError(gettext("无法连接 OCR 服务 {url}，请确认服务已启动并检查端口", url=self.url)) from error
        except UnicodeError as error:
            raise ValueError(gettext("OCR 服务返回了无法读取的文字编码")) from error

    def check(self):
        self.backend = None
        raw = self._request("/health", accept="application/json, text/plain")
        if AUDIVERIS_HEALTH.fullmatch(raw.strip()):
            self.backend = "audiveris"
            return
        reply = _json_reply(raw)
        if reply.get("status") != "ok":
            raise ValueError(gettext("OCR 服务已连接，但尚未就绪"))
        self.backend = "photoscore"

    def recognize(self, raster):
        buffer = BytesIO()
        raster.save(buffer, format="PNG")
        if buffer.tell() > MAX_PNG_BYTES:
            raise ValueError(gettext("谱表裁图超过 OCR 服务的 12 MB 上限"))
        if self.backend is None:
            self.check()
        if self.backend == "audiveris":
            raw = self._request("/ocr?" + self.audiveris_query, buffer.getvalue(), accept="text/plain")
            words = _audiveris_words(raw)
        else:
            words = _json_reply(self._request("/v1/ocr", buffer.getvalue())).get("words")
        if not isinstance(words, list) or any(not _is_word(word) for word in words):
            raise ValueError(gettext("OCR 服务返回了无法读取的文字或坐标"))
        return words


def _json_reply(raw):
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(gettext("OCR 服务已连接，但接口格式不兼容")) from error
    if (not isinstance(payload, dict) or type(payload.get("protocol")) is not int
            or payload["protocol"] != OCR_PROTOCOL):
        raise ValueError(gettext("OCR 服务已连接，但接口版本不兼容"))
    return payload


def _audiveris_words(raw):
    """Convert Audiveris text records into the editor's word boxes."""
    words = []
    line = -1
    confidence = 0
    try:
        for record in raw.splitlines():
            if not record:
                continue
            kind, *fields = record.split("\t")
            if kind == "L" and len(fields) == 6:
                line += 1
                confidence = float(fields[0])
            elif kind == "W" and len(fields) in {5, 6} and line >= 0:
                left, top, width, height = map(int, fields[:4])
                score = float(fields[5]) if len(fields) == 6 else confidence
                words.append({"text": fields[4], "bounds": [left, top, left + width, top + height],
                              "confidence": score, "line": line})
            elif kind != "C" or len(fields) != 5 or line < 0:
                raise ValueError("Unexpected OCR record")
    except (ValueError, OverflowError) as error:
        raise ValueError(gettext("Audiveris OCR 服务返回了无法读取的歌词记录")) from error
    return words


def _is_word(word):
    if not isinstance(word, dict):
        return False
    bounds = word.get("bounds")
    confidence = word.get("confidence")
    line = word.get("line")
    return (isinstance(word.get("text"), str)
            and isinstance(bounds, list) and len(bounds) == 4 and all(type(value) is int for value in bounds)
            and type(confidence) in {int, float} and 0 <= confidence <= 1 and isfinite(confidence)
            and type(line) is int and line >= 0)
