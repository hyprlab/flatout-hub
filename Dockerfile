FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    FLASK_APP=flatout

# gpg encrypts backups and opens them again on restore.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gnupg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY flatout ./flatout
COPY run.py LICENSE CHANGELOG.md ./

RUN useradd --create-home --uid 1000 hub \
    && mkdir -p /data \
    && chown -R hub:hub /data /app
USER hub

VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# One worker plus threads, on purpose: the job thread and the schedule must
# exist exactly once, and SQLite is happiest with a single writing process.
# Restoring a large backup needs the long timeout.
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--timeout", "900", \
     "--access-logfile", "-", "--bind", "0.0.0.0:8000", "flatout:create_app()"]
