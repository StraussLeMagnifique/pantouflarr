FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt LICENSE ./
RUN pip install --no-cache-dir -r requirements.txt
COPY pantouflarr pantouflarr
RUN python -m compileall -q pantouflarr && install -d -o 1000 -g 1000 /config

# /config: settings.toml, data/ and, if any, the extensions. These variables win over the file.
ENV PANTOUFLARR_SETTINGS=/config/settings.toml \
    PANTOUFLARR_SERVER_DATA=/config/data \
    PANTOUFLARR_SERVER_LISTEN=0.0.0.0:8787 \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 MALLOC_ARENA_MAX=4

USER 1000:1000
EXPOSE 8787
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/healthz', timeout=4)"]
ENTRYPOINT ["python", "-m", "pantouflarr"]
