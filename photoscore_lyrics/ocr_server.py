"""Run the PaddleOCR HTTP service in its own Python environment."""

import argparse
from io import BytesIO
import logging
import os
from pathlib import Path
from secrets import compare_digest
from threading import Lock

from PIL import Image, UnidentifiedImageError

from .ocr_protocol import MAX_PNG_BYTES, MAX_PNG_PIXELS, OCR_PROTOCOL


DETECTOR = "PP-OCRv5_mobile_det"
RECOGNIZER = "PP-OCRv5_server_rec"
LOGGER = logging.getLogger("photoscore_lyrics.ocr")


class PaddleRecognizer:
    def __init__(self, models: Path | None, device: str):
        if models is not None:
            for name in (DETECTOR, RECOGNIZER):
                if not (models / name / "inference.yml").is_file():
                    raise ValueError(f"Model directory is missing {models / name / 'inference.yml'}")
        # Let PaddleX use its cache or download these two models on first startup.
        os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(Path.home() / ".photoscore-lyrics" / "ocr-models"))
        os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import PaddleOCR

        self.engine = PaddleOCR(
            text_detection_model_name=DETECTOR,
            text_recognition_model_name=RECOGNIZER,
            text_detection_model_dir=str(models / DETECTOR) if models is not None else None,
            text_recognition_model_dir=str(models / RECOGNIZER) if models is not None else None,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            device=device,
            enable_mkldnn=False,
            cpu_threads=3,
        )
        self.lock = Lock()

    def recognize(self, image):
        import numpy as np

        # PaddleOCR expects BGR arrays, while Pillow decodes PNG to RGB.
        raster = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        words = []
        line = 0
        with self.lock:
            for page in self.engine.predict(raster, return_word_box=True, text_det_limit_side_len=2048,
                                            text_det_limit_type="max"):
                for tokens, boxes, score in zip(page["text_word"], page["text_word_boxes"],
                                                 page["rec_scores"], strict=True):
                    words.extend({"text": word, "bounds": [int(value) for value in box],
                                  "confidence": float(score), "line": line}
                                 for word, box in zip(tokens, boxes, strict=True))
                    line += 1
        return words


def _read_png(data):
    with Image.open(BytesIO(data), formats=("PNG",)) as image:
        if image.width * image.height > MAX_PNG_PIXELS or getattr(image, "is_animated", False):
            raise ValueError("Use a single PNG frame with at most 24 million pixels")
        return image.convert("RGB")


def create_app(recognizer, token=None):
    from fastapi import FastAPI, HTTPException, Request
    from starlette.concurrency import run_in_threadpool

    app = FastAPI(title="PhotoScore Lyrics OCR", version=str(OCR_PROTOCOL))
    authorization = f"Bearer {token}".encode("utf-8") if token else None

    @app.get("/health")
    def health():
        return {"status": "ok", "protocol": OCR_PROTOCOL}

    @app.post("/v1/ocr")
    async def recognize(request: Request):
        supplied = request.headers.get("authorization", "").encode("utf-8")
        if authorization and not compare_digest(authorization, supplied):
            raise HTTPException(status_code=401, detail="A matching bearer token is required",
                                headers={"WWW-Authenticate": "Bearer"})
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "image/png":
            raise HTTPException(status_code=415, detail="Send a PNG image with Content-Type: image/png")

        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_PNG_BYTES:
                raise HTTPException(status_code=413, detail="PNG body exceeds 12 MB")
            payload.extend(chunk)
        try:
            image = await run_in_threadpool(_read_png, payload)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as error:
            raise HTTPException(status_code=422, detail="Invalid or unsupported PNG") from error
        try:
            words = await run_in_threadpool(recognizer.recognize, image)
        except Exception as error:
            LOGGER.exception("PaddleOCR inference failed")
            raise HTTPException(status_code=500, detail="OCR inference failed") from error
        return {"protocol": OCR_PROTOCOL, "words": words}

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8872)
    parser.add_argument("--device", default="cpu", help="Paddle device, such as cpu or gpu:0")
    parser.add_argument("--models", type=Path, help="Directory containing both model directories for offline use")
    options = parser.parse_args(argv)
    if not 1 <= options.port <= 65535:
        parser.error("port must be between 1 and 65535")

    try:
        import uvicorn

        logging.basicConfig(level=logging.INFO)
        LOGGER.info("Loading PaddleOCR models on %s", options.device)
        recognizer = PaddleRecognizer(options.models, options.device)
        app = create_app(recognizer, token=os.environ.get("LYRIC_OCR_TOKEN"))
    except (ImportError, ValueError, RuntimeError, OSError) as error:
        parser.exit(1, f"Could not start the OCR service: {error}\n")

    uvicorn.run(app, host=options.host, port=options.port, limit_concurrency=8)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
