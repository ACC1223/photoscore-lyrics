FROM python:3.13-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PADDLE_PDX_CACHE_HOME=/models
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home ocr \
    && install -d -o ocr -g ocr /models

COPY pyproject.toml README.md LICENSE ./
COPY photoscore_lyrics ./photoscore_lyrics
RUN python -m pip install --no-cache-dir paddlepaddle==3.3.0 \
      --index-url https://www.paddlepaddle.org.cn/packages/stable/cpu/ \
    && python -m pip install --no-cache-dir ".[ocr]"

USER ocr
EXPOSE 8872
CMD ["photoscore-lyrics-ocr", "--host", "0.0.0.0", "--port", "8872", "--device", "cpu"]
