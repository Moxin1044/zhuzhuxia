FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    SPIDER_DATA_DIR=/data \
    SPIDER_ENV=production

WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
ARG INSTALL_PLAYWRIGHT=true
RUN pip install -r requirements.txt \
    && if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then \
         pip install playwright==1.61.0 \
         && python -m playwright install --with-deps chromium \
         && rm -rf /var/lib/apt/lists/*; \
       fi

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg nfs-common \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 spider \
    && useradd --uid 10001 --gid spider --create-home spider \
    && mkdir -p /data/plugins \
    && chown -R spider:spider /data
COPY --chown=spider:spider backend/app ./app
COPY --chown=spider:spider backend/scripts ./scripts
COPY --chown=spider:spider docs /docs
COPY --chown=spider:spider backend/var/plugins/example_api_plugin.py /data/plugins/
USER spider
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
