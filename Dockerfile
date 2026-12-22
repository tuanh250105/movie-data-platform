# =============================================================================
# Movie Lakehouse & Recommendation Platform - Serving API Dockerfile
# =============================================================================
FROM python:3.14-slim

# Prevent Python from writing .pyc files and enable unbuffered logging
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    API_HOST=0.0.0.0 \
    API_PORT=5000

WORKDIR /app

# Install slim serving dependencies only
COPY requirements-serving.txt .
RUN pip install --no-cache-dir -r requirements-serving.txt

# Copy application code and precomputed model artifacts (data/gold not required at runtime)
COPY src/ ./src/
COPY models/ ./models/

# Create non-root user (uid 1000) and writable mount points for Slow-Path, Refresher & SQLite user store
RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/data/raw /app/data/silver /app/data/gold /app/data/user \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 5000

# Container healthcheck using Python stdlib urllib (no curl / apt-get required)
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=3)" || exit 1

# Launch Gunicorn WSGI production server (1 worker + 4 threads keeps a single model copy & rate limiter in RAM)
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", "--timeout", "60", "--chdir", "src/serving", "app:app"]
