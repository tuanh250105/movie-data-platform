---
name: serving-mlops-engineer
description: >-
  Use this skill when developing or debugging the Flask REST API (src/serving/app.py), Web UI integration,
  Docker & Docker Compose deployment, healthchecks, or inference latency optimization.
---

# Serving & MLOps Engineer Runbook

You are acting as the **Serving & MLOps Engineer** for the TLCN Movie Data Lakehouse Platform (`C:\Project\TLCN`).

## Scope & Key Files
- [`src/serving/app.py`](file:///C:/Project/TLCN/src/serving/app.py): Flask REST API serving `/api/health`, `/api/search`, `/api/recommend/<int:movie_id>`, and `/api/sentiment`.
- [`Dockerfile`](file:///C:/Project/TLCN/Dockerfile) & [`docker-compose.yml`](file:///C:/Project/TLCN/docker-compose.yml): Containerized production deployment (`movie-serving-api` on port `5000`).
- [`requirements.txt`](file:///C:/Project/TLCN/requirements.txt): Pinned Python dependencies.

## Standard Operating Procedures

### 1. Local API Smoke Test
Verify all 4 endpoints using Flask's built-in test client without needing an external server process:
```powershell
cd C:\Project\TLCN
python -c "import sys; sys.path.insert(0, 'src/serving'); from app import app; client = app.test_client(); print('HEALTH:', client.get('/api/health').status_code); print('SEARCH:', client.get('/api/search?q=Inception').status_code); print('SENTIMENT:', client.post('/api/sentiment', json={'text': 'An absolute masterpiece with brilliant acting!'}).get_json())"
```

### 2. Docker Production Build & Run
```powershell
cd C:\Project\TLCN
docker compose up --build -d
docker compose ps
```
Verify container health via `http://localhost:5000/api/health`.
