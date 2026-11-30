FROM python:3.11-slim

# System OpenMP runtime required by XGBoost / scikit-learn
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Run container as non-root UID 1000 with writable /app and /app/data directories
RUN useradd -m -u 1000 user \
    && mkdir -p /app /app/data /app/reports /app/models_saved \
    && chown -R user:user /app

ENV HOME=/home/user \
    PATH="/home/user/.local/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib \
    DATABASE_PATH=/app/data/collision_queries.db \
    PORT=7860 \
    INIT_ON_IMPORT=1

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY --chown=user:user . /app
RUN chown -R user:user /app && chmod -R u+rwX /app

USER user

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=10s --start-period=45s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"7860\")}/api/health', timeout=5)" || exit 1

CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-7860} --workers 1 --threads 4 --timeout 180 --preload backend.app:app"]
