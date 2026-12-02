FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 PORT=8765 HF_HOME=/app/.model-cache \
    HF_HUB_DISABLE_PROGRESS_BARS=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1 SIMIACCESS_PRELOAD_MODELS=1

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 tesseract-ocr tesseract-ocr-spa \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 simiaccess \
    && install -d -o simiaccess -g simiaccess /app/.model-cache

COPY requirements.txt requirements-modelos.txt ./
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.6,<3" \
    && pip install --no-cache-dir -r requirements.txt -r requirements-modelos.txt

COPY simiaccess ./simiaccess
USER simiaccess
CMD ["python", "-m", "simiaccess.api"]
