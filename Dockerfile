# =============================================================================
# Movie Lakehouse & Recommendation Platform - Serving API Dockerfile
# =============================================================================
FROM python:3.12-slim

# Prevent Python from writing .pyc files and enable unbuffered logging
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    API_HOST=0.0.0.0 \
    API_PORT=5000

WORKDIR /app

# Install minimal system dependencies for health checks and fast math libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code, precomputed models, and Gold lakehouse data
COPY src/ ./src/
COPY models/ ./models/
COPY data/gold/ ./data/gold/

# Expose serving port
EXPOSE 5000

# Container healthcheck against /api/health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:5000/api/health || exit 1

# Launch Flask REST API
CMD ["python", "src/serving/app.py"]
