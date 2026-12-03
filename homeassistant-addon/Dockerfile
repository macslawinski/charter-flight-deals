FROM python:3.12-slim

# /app is the repo root for ingest.config (config/sources.toml, .env next to it).
WORKDIR /app
COPY pyproject.toml ./
COPY ingest ./ingest
COPY config ./config
RUN pip install --no-cache-dir .
COPY run.sh /run.sh
RUN chmod +x /run.sh

CMD ["/run.sh"]
