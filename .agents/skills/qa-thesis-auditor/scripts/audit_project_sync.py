"""
Automated Cross-Layer & Thesis Documentation Auditor for TLCN Data Lakehouse Platform.
Checks:
1. Bronze, Silver, and Gold manifest status, 5-table movie parity, Silver rated+unlabeled integrity, Gold 20 columns.
2. Timestamp ordering across layers: Bronze <= Silver <= Gold <= Sentiment model.
3. Sentiment clean_test / full_test metrics and 4 regression SLA guardrails.
4. Forbidden stale strings & required strings derived from docs/facts.json across README.md and docs/*.md.
5. Exact-match verification of all <!-- AUTO:BEGIN ... --> / <!-- AUTO:END ... --> blocks via docs/sync_docs.py.
"""

import json
import os
import sys
from datetime import datetime, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs")
if DOCS_DIR not in sys.path:
    sys.path.insert(0, DOCS_DIR)

from sync_docs import fmt_int, fmt_dec, fmt_pct, sync_markdown_files

FORBIDDEN_STALE_STRINGS = [
    "15.049",
    "15,049",
    "15049",
    "14.336",
    "14.245",
    "79,64",
    "79.64",
    "80,37",
    "80.37",
    "85,78",
    "85.78",
    "0,8973",
    "0.8973",
    "0,8989",
    "0.8989",
    "0.80 Sim",
    "0,80 Sim",
    "21 thuộc tính",
    "Superset",
    "Exponential Backoff",
    "0.25s",
    "King & Zeng",
    "lọc cộng tác đã triển khai",
    "collaborative filtering implemented",
    "src/pipeline/spark_session.py",
    "vượt most_popular",
    "vượt `most_popular`",
    "tốt hơn most_popular",
    "tốt hơn `most_popular`",
    "do UDF Python",
    "1.178",
    "7,42%",
    "C:\\Project\\",
]

DOC_FILES = [
    "README.md",
    "docs/THIET_KE_KY_THUAT_KHOA_LUAN.md",
    "docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md",
]

AUXILIARY_DOCS = [
    "docs/powerbi.md",
    "docs/DEPLOY.md",
    "docs/PRIVACY.md",
    "docs/LIMITATIONS.md",
]


def load_json(rel_path: str):
    full_path = os.path.join(PROJECT_ROOT, rel_path)
    if not os.path.exists(full_path):
        return None
    with open(full_path, "r", encoding="utf-8") as f:
        return json.load(f)


def safe_int_str(val) -> str:
    return f"{int(val):,}" if isinstance(val, (int, float)) and not isinstance(val, bool) else "N/A"


def parse_iso_utc(ts_str):
    if not ts_str or not isinstance(ts_str, str):
        return None
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except ValueError:
        return None


def main():
    ci_mode = "--ci" in sys.argv
    print("=" * 76)
    print(f"TLCN DATA LAKEHOUSE - E2E MANIFEST, FACTS & DOCUMENTATION AUDIT{' (CI MODE)' if ci_mode else ''}")
    print("=" * 76)

    bronze = load_json("data/raw/bronze_manifest.json")
    silver = load_json("data/silver/silver_manifest.json")
    gold = load_json("data/gold/gold_manifest.json")
    sentiment = load_json("models/sentiment_metrics.json")
    facts = load_json("docs/facts.json")

    issues = []

    if not ci_mode:
        if not bronze or bronze.get("status") != "SUCCESS":
            issues.append("[CRITICAL] bronze_manifest.json missing or status != SUCCESS")
        if not silver or silver.get("status") != "SUCCESS":
            issues.append("[CRITICAL] silver_manifest.json missing or status != SUCCESS")
        if not gold or gold.get("status") != "SUCCESS":
            issues.append("[CRITICAL] gold_manifest.json missing or status != SUCCESS")
    else:
        print("[CI Mode] Skipping gitignored data/* manifest checks; validating models/, docs/facts.json, Markdown & DOCX.")

    if not sentiment:
        issues.append("[CRITICAL] models/sentiment_metrics.json missing")
    if not facts:
        issues.append("[CRITICAL] docs/facts.json missing")

    # 1. Cross-layer parity & structural invariants
    if bronze and silver and gold:
        b_tables = {t["table_name"]: t for t in bronze.get("tables", [])}
        movie_5 = ["movies_metadata", "credits", "keywords", "links", "ratings"]
        b_5_counts = {name: (b_tables.get(name) or {}).get("row_count") for name in movie_5}
        if len(set(b_5_counts.values())) != 1 or None in b_5_counts.values():
            issues.append(f"[PARITY ERROR] Bronze 5 movie tables mismatch: {b_5_counts}")

        b_movies = b_5_counts["movies_metadata"]
        b_reviews = (b_tables.get("reviews") or {}).get("row_count")

        s_tables = {t["table_name"]: t for t in silver.get("tables", [])}
        s_movies = (s_tables.get("silver_movies") or {}).get("row_count")
        s_reviews = (s_tables.get("silver_reviews") or {}).get("row_count")

        g_fs = gold.get("feature_store", {})
        g_movies = g_fs.get("row_count")
        g_cols = g_fs.get("col_count")

        print(
            f"[Manifest Truth] Movies Row Count : Bronze={safe_int_str(b_movies)} | "
            f"Silver={safe_int_str(s_movies)} | Gold={safe_int_str(g_movies)} (Gold cols={g_cols})"
        )
        print(
            f"[Manifest Truth] Reviews Row Count: Bronze={safe_int_str(b_reviews)} | "
            f"Silver={safe_int_str(s_reviews)}"
        )

        if not (b_movies == s_movies == g_movies):
            issues.append(
                f"[PARITY ERROR] Movie row count mismatch across layers: "
                f"Bronze={b_movies}, Silver={s_movies}, Gold={g_movies}"
            )
        if b_reviews != s_reviews:
            issues.append(f"[PARITY ERROR] Review row count mismatch: Bronze={b_reviews}, Silver={s_reviews}")
        if g_cols != 20:
            issues.append(f"[SCHEMA ERROR] Gold feature_store col_count={g_cols} (expected 20)")

        # Silver rated + unlabeled == total
        rev_chk = (silver.get("checks") or {}).get("reviews_rating_integrity") or {}
        s_rated = rev_chk.get("rated_reviews_count")
        s_unlabeled = rev_chk.get("unrated_reviews_count")
        s_total = rev_chk.get("total_reviews")
        if None in (s_rated, s_unlabeled, s_total) or (s_rated + s_unlabeled != s_total):
            issues.append(
                f"[SILVER INTEGRITY] rated ({s_rated}) + unlabeled ({s_unlabeled}) != total ({s_total})"
            )

        # 2. Timestamp ordering: Bronze <= Silver <= Gold
        ts_b = parse_iso_utc(bronze.get("timestamp"))
        ts_s = parse_iso_utc(silver.get("timestamp"))
        ts_g = parse_iso_utc(gold.get("timestamp"))
        sent_path = os.path.join(PROJECT_ROOT, "models", "sentiment_pipeline.joblib")
        ts_m = datetime.fromtimestamp(os.path.getmtime(sent_path), tz=timezone.utc) if os.path.exists(sent_path) else None

        print(
            f"[Timestamps UTC] Bronze={bronze.get('timestamp')} | Silver={silver.get('timestamp')} | "
            f"Gold={gold.get('timestamp')}"
        )
        if ts_b and ts_s and ts_b > ts_s:
            issues.append(f"[STALE LAYER] Bronze ({bronze.get('timestamp')}) is newer than Silver ({silver.get('timestamp')})")
        if ts_s and ts_g and ts_s > ts_g:
            issues.append(f"[STALE LAYER] Silver ({silver.get('timestamp')}) is newer than Gold ({gold.get('timestamp')})")
        if ts_m and ts_g and ts_m > ts_g:
            issues.append(f"[STALE LAYER] Sentiment model ({ts_m.isoformat()}) is newer than Gold manifest ({gold.get('timestamp')})")

    # 3. Sentiment clean_test & full_test verification
    if sentiment:
        clean_t = sentiment.get("clean_test")
        full_t = sentiment.get("full_test")
        if not isinstance(clean_t, dict) or not isinstance(full_t, dict):
            issues.append("[SENTIMENT SCHEMA] sentiment_metrics.json missing 'clean_test' or 'full_test' blocks")
        else:
            acc = clean_t.get("accuracy")
            bal_acc = clean_t.get("balanced_accuracy")
            macro_f1 = clean_t.get("macro_f1")
            roc_auc = clean_t.get("roc_auc")
            print(
                f"[ML Metrics]     Sentiment ({sentiment.get('variant_name')}) Clean Test ({safe_int_str(clean_t.get('samples'))}): "
                f"Acc={acc*100:.2f}% | BalAcc={bal_acc*100:.2f}% | MacroF1={macro_f1*100:.2f}% | ROC-AUC={roc_auc:.4f}"
            )
            sla_floors = {"accuracy": 0.83, "balanced_accuracy": 0.79, "macro_f1": 0.78, "roc_auc": 0.89}
            for k, floor in sla_floors.items():
                v = clean_t.get(k)
                if v is None or float(v) < floor:
                    issues.append(f"[SLA VIOLATION] Sentiment clean_test.{k}={v} < {floor}")

    # 4. Documentation Forbidden Stale Strings & Required Strings from docs/facts.json
    if facts:
        req_movies = fmt_int(facts["gold"]["row_count"])
        req_f1 = fmt_pct(facts["sentiment"]["clean_test"]["macro_f1"], True)
        req_auc = fmt_dec(facts["sentiment"]["clean_test"]["roc_auc"], 4)
        required_strings = [req_movies, req_f1, req_auc]

        print("-" * 76)
        print("DOCUMENTATION SYNC CHECK (FORBIDDEN STALE + REQUIRED FACTS):")
        for rel_doc in DOC_FILES:
            full_doc = os.path.join(PROJECT_ROOT, rel_doc)
            if not os.path.exists(full_doc):
                issues.append(f"[DOC MISSING] {rel_doc} not found")
                continue
            with open(full_doc, "r", encoding="utf-8") as f:
                content = f.read()

            found_stale = [s for s in FORBIDDEN_STALE_STRINGS if s in content]
            missing_req = [s for s in required_strings if s not in content]

            if found_stale:
                issues.append(f"[DOC DRIFT] {rel_doc} contains forbidden stale string(s): {found_stale}")
            if missing_req:
                issues.append(f"[DOC DRIFT] {rel_doc} missing required facts.json string(s): {missing_req}")
            if not found_stale and not missing_req:
                print(f"  [OK]   {rel_doc}: Clean (0 stale strings, all required facts present)")
            else:
                print(f"  [WARN] {rel_doc}: stale={found_stale}, missing={missing_req}")

        for aux_doc in AUXILIARY_DOCS:
            full_aux = os.path.join(PROJECT_ROOT, aux_doc)
            if not os.path.exists(full_aux):
                issues.append(f"[DOC MISSING] {aux_doc} not found")
                continue
            with open(full_aux, "r", encoding="utf-8") as f:
                aux_content = f.read()
            aux_stale = [s for s in FORBIDDEN_STALE_STRINGS if s in aux_content]
            if aux_stale:
                issues.append(f"[DOC DRIFT] {aux_doc} contains forbidden stale string(s): {aux_stale}")
            else:
                print(f"  [OK]   {aux_doc}: Clean (0 stale strings)")

        # 5. Exact-match verification of all AUTO:BEGIN / AUTO:END blocks
        _, auto_drifts = sync_markdown_files(write=False)
        for d in auto_drifts:
            issues.append(d)
        if not auto_drifts:
            print("  [OK]   All <!-- AUTO:BEGIN/END --> blocks match docs/facts.json byte-for-byte")
        else:
            for d in auto_drifts:
                print(f"  [WARN] {d}")

        # 6. Scan generated Word DOCX (paragraphs + all table cells) for forbidden stale strings
        docx_rel = "docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.docx"
        docx_full = os.path.join(PROJECT_ROOT, docx_rel)
        if os.path.exists(docx_full):
            try:
                import docx as _docx

                d_obj = _docx.Document(docx_full)
                chunks = [p.text for p in d_obj.paragraphs]
                for tbl in d_obj.tables:
                    for row in tbl.rows:
                        for cell in row.cells:
                            chunks.append(cell.text)
                docx_text = "\n".join(chunks)
                docx_stale = [s for s in FORBIDDEN_STALE_STRINGS if s in docx_text]
                docx_missing = [s for s in required_strings if s not in docx_text]
                if docx_stale:
                    issues.append(f"[DOCX DRIFT] {docx_rel} contains forbidden stale string(s): {docx_stale}")
                if docx_missing:
                    issues.append(f"[DOCX DRIFT] {docx_rel} missing required facts.json string(s): {docx_missing}")
                if not docx_stale and not docx_missing:
                    print(f"  [OK]   {docx_rel}: Clean (0 stale strings across paragraphs & tables, all required facts present)")
                else:
                    print(f"  [WARN] {docx_rel}: stale={docx_stale}, missing={docx_missing}")
            except ImportError:
                print(f"  [SKIP] {docx_rel}: python-docx not installed")

    print("=" * 76)
    if issues:
        print(f"AUDIT RESULT: {len(issues)} ISSUE(S) FOUND:")
        for idx, issue in enumerate(issues, 1):
            print(f"  {idx}. {issue}")
        sys.exit(1)
    else:
        print("AUDIT RESULT: ALL CHECKS PASSED (100% SYNCHRONIZED)")
        sys.exit(0)


if __name__ == "__main__":
    main()
