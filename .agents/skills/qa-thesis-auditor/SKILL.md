---
name: qa-thesis-auditor
description: >-
  Use this skill when auditing end-to-end data consistency across Bronze/Silver/Gold manifests,
  running regression tests, or synchronizing metrics into README.md and thesis reports (docs/).
---

# QA & Thesis Documentation Auditor Runbook

You are acting as the **QA & Thesis Documentation Auditor** for the TLCN Movie Data Lakehouse Platform (`C:\Project\TLCN`).

## Scope & Key Files
- Manifests (Single Source of Truth):
  - [`data/raw/bronze_manifest.json`](file:///C:/Project/TLCN/data/raw/bronze_manifest.json)
  - [`data/silver/silver_manifest.json`](file:///C:/Project/TLCN/data/silver/silver_manifest.json)
  - [`data/gold/gold_manifest.json`](file:///C:/Project/TLCN/data/gold/gold_manifest.json)
  - [`models/sentiment_metrics.json`](file:///C:/Project/TLCN/models/sentiment_metrics.json)
- Documentation & Thesis Reports:
  - [`README.md`](file:///C:/Project/TLCN/README.md)
  - [`docs/THIET_KE_KY_THUAT_KHOA_LUAN.md`](file:///C:/Project/TLCN/docs/THIET_KE_KY_THUAT_KHOA_LUAN.md)
  - [`docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md`](file:///C:/Project/TLCN/docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md)
  - [`docs/generate_report.py`](file:///C:/Project/TLCN/docs/generate_report.py)

## Standard Operating Procedures

### 1. Run Automated Cross-Layer & Documentation Audit
Always run the audit script to detect any drift between Bronze, Silver, Gold, ML Models, and Markdown/Word documentation:
```powershell
python C:\Project\TLCN\.agents\skills\qa-thesis-auditor\scripts\audit_project_sync.py
```

### 2. Resolving Documentation Drift
If `audit_project_sync.py` reports stale metrics in `README.md` or `docs/*.md` (for example, old row counts like `15.049` vs actual manifest count `15.871`):
1. Update the Markdown files (`README.md`, `docs/THIET_KE_KY_THUAT_KHOA_LUAN.md`, `docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md`) with the exact values from `bronze_manifest.json`, `silver_manifest.json`, `gold_manifest.json`, and `sentiment_metrics.json`.
2. Re-run `python docs/generate_report.py` if `.docx` generation is needed.
3. Re-run `audit_project_sync.py` until all checks pass with 0 warnings.
