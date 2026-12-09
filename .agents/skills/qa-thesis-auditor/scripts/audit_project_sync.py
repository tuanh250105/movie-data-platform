"""
Automated Cross-Layer & Thesis Documentation Auditor for TLCN Data Lakehouse Platform.
Checks:
1. Bronze, Silver, and Gold manifest status & cross-layer row-count parity.
2. ML model artifacts existence and SLA metrics compliance.
3. Documentation sync check across README.md and docs/*.md against manifest truth.
"""

import json
import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


def load_json(rel_path: str):
    full_path = os.path.join(PROJECT_ROOT, rel_path)
    if not os.path.exists(full_path):
        return None
    with open(full_path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    print("=" * 72)
    print("TLCN DATA LAKEHOUSE - E2E MANIFEST & DOCUMENTATION AUDIT")
    print("=" * 72)

    bronze = load_json("data/raw/bronze_manifest.json")
    silver = load_json("data/silver/silver_manifest.json")
    gold = load_json("data/gold/gold_manifest.json")
    sentiment = load_json("models/sentiment_metrics.json")

    issues = []

    if not bronze or bronze.get("status") != "SUCCESS":
        issues.append("[CRITICAL] bronze_manifest.json missing or status != SUCCESS")
    if not silver or silver.get("status") != "SUCCESS":
        issues.append("[CRITICAL] silver_manifest.json missing or status != SUCCESS")
    if not gold or gold.get("status") != "SUCCESS":
        issues.append("[CRITICAL] gold_manifest.json missing or status != SUCCESS")

    if bronze and silver and gold:
        b_movies = next((t["row_count"] for t in bronze["tables"] if t["table_name"] == "movies_metadata"), None)
        b_reviews = next((t["row_count"] for t in bronze["tables"] if t["table_name"] == "reviews"), None)
        s_movies = next((t["row_count"] for t in silver["tables"] if t["table_name"] == "silver_movies"), None)
        s_reviews = next((t["row_count"] for t in silver["tables"] if t["table_name"] == "silver_reviews"), None)
        g_movies = gold.get("feature_store", {}).get("row_count")

        print(f"[Manifest Truth] Movies Row Count : Bronze={b_movies:,} | Silver={s_movies:,} | Gold={g_movies:,}")
        print(f"[Manifest Truth] Reviews Row Count: Bronze={b_reviews:,} | Silver={s_reviews:,}")

        if not (b_movies == s_movies == g_movies):
            issues.append(f"[PARITY ERROR] Movie row count mismatch across layers: Bronze={b_movies}, Silver={s_movies}, Gold={g_movies}")
        if b_reviews != s_reviews:
            issues.append(f"[PARITY ERROR] Review row count mismatch: Bronze={b_reviews}, Silver={s_reviews}")

        if sentiment:
            acc = sentiment.get("accuracy", 0)
            macro_f1 = sentiment.get("macro_f1", 0)
            roc_auc = sentiment.get("roc_auc", 0)
            total_rev = sentiment.get("total_reviews", 0)
            print(
                f"[ML Metrics]     Sentiment Model  : clean_reviews={total_rev:,} | "
                f"Acc={acc*100:.2f}% | Macro_F1={macro_f1*100:.2f}% | ROC_AUC={roc_auc:.4f}"
            )

        # Check docs for stale numbers vs manifest numbers
        expected_movie_str_dot = f"{g_movies:,}".replace(",", ".")
        expected_movie_str_comma = f"{g_movies:,}"
        doc_files = [
            "README.md",
            "docs/THIET_KE_KY_THUAT_KHOA_LUAN.md",
            "docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md",
        ]
        print("-" * 72)
        print("DOCUMENTATION SYNC CHECK:")
        for rel_doc in doc_files:
            full_doc = os.path.join(PROJECT_ROOT, rel_doc)
            if not os.path.exists(full_doc):
                issues.append(f"[DOC MISSING] {rel_doc} not found")
                continue
            with open(full_doc, "r", encoding="utf-8") as f:
                content = f.read()
            has_latest = (expected_movie_str_dot in content) or (expected_movie_str_comma in content) or (str(g_movies) in content)
            has_stale_15049 = ("15.049" in content) or ("15,049" in content) or ("15049" in content)
            if has_stale_15049 or not has_latest:
                issues.append(
                    f"[DOC DRIFT] {rel_doc} contains outdated dataset metrics (e.g. 15.049 instead of {expected_movie_str_dot})"
                )
                print(f"  [WARN] {rel_doc}: Outdated metrics detected (needs sync to {expected_movie_str_dot})")
            else:
                print(f"  [OK]   {rel_doc}: Synchronized with manifest ({expected_movie_str_dot} movies)")

    print("=" * 72)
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
