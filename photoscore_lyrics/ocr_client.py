"""Submit a staff crop to the separately deployed OCR service."""

from io import BytesIO
import json
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .ocr_protocol import MAX_JSON_BYTES, MAX_PNG_BYTES, OCR_PROTOCOL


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
    raise ValueError("请输入 OCR 服务的 HTTP 或 HTTPS 地址，例如 http://127.0.0.1:8872")


class OcrClient:
    def __init__(self, url: str, token: str | None = None, timeout: float = 120):
        self.url = service_url(url)
        self.token = token
        self.timeout = timeout
        self.opener = build_opener(_NoRedirect())

    def _request(self, endpoint, data=None):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if data is not None:
            headers["Content-Type"] = "image/png"
        request = Request(self.url + endpoint, data=data, headers=headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_JSON_BYTES + 1)
            if len(raw) > MAX_JSON_BYTES:
                raise ValueError("OCR 服务响应过大")
            payload = json.loads(raw)
        except HTTPError as error:
            error.close()
            raise ValueError(f"OCR 服务请求失败（HTTP {error.code}），请检查服务日志和连接设置") from error
        except (URLError, TimeoutError, OSError) as error:
            raise ValueError(f"无法连接 OCR 服务 {self.url}，请确认服务已启动并检查端口") from error
        except (UnicodeError, json.JSONDecodeError) as error:
            raise ValueError("OCR 服务返回了无效的 JSON") from error
        if not isinstance(payload, dict) or payload.get("protocol") != OCR_PROTOCOL:
            raise ValueError("OCR 服务接口不兼容，请使用本项目的 OCR 服务")
        return payload

    def check(self):
        if self._request("/health").get("status") != "ok":
            raise ValueError("OCR 服务尚未就绪")

    def recognize(self, raster):
        buffer = BytesIO()
        raster.save(buffer, format="PNG")
        if buffer.tell() > MAX_PNG_BYTES:
            raise ValueError("谱表裁图超过 OCR 服务的 12 MB 上限")
        words = self._request("/v1/ocr", buffer.getvalue()).get("words")
        if not isinstance(words, list) or any(not _is_word(word) for word in words):
            raise ValueError("OCR 服务返回了无法读取的文字或坐标")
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
