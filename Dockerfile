FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY server/ server/
# scenarios.json drives the mock calls; tests/fixtures holds the synthetic TTS audio, if it was generated.
COPY tests/ tests/

RUN useradd --create-home --uid 10001 app
USER app

# No access log: request lines carry the sign-in token in the WebSocket query string.
CMD exec uvicorn server.main:app --host 0.0.0.0 --port ${PORT} --no-access-log --proxy-headers --forwarded-allow-ips="*"
