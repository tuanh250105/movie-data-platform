"""
Automated Cross-Layer & Documentation Auditor for Movie & TV Show Data Lakehouse Platform.
Checks:
1. Bronze, Silver, and Gold manifest status, 5-table movie parity, Silver rated+unlabeled integrity, Gold 20 columns.
2. Timestamp ordering across layers: Bronze <= Silver <= Gold <= Sentiment model.
3. Sentiment clean_test / full_test metrics and 4 regression SLA guardrails.
4. Forbidden stale strings (incl. Zero-PII & legacy thesis labels), required strings, numeric + NDCG/HR 95% CI alignment, and actual unit test count across README.md, CHANGELOG.md, docs/*.md, and requirements.txt.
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
    "5.005",
    "51,47",
    "81,57",
    "0,0727",
    "0,0841",
    "0,0870",
    "0,0710",
    "0,0173",
    "5,23%",
    "Zero-PII",
    "zero-pii",
]

DOC_FILES = [
    "README.md",
    "docs/THIET_KE_KY_THUAT_KHOA_LUAN.md",
    "docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md",
]

AUXILIARY_DOCS = [
    "CHANGELOG.md",
    "docs/powerbi.md",
    "docs/DEPLOY.md",
    "docs/PRIVACY.md",
    "docs/LIMITATIONS.md",
    "docs/eval_protocols_phase10.md",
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
    print(f"MOVIE DATA LAKEHOUSE - E2E MANIFEST, FACTS & DOCUMENTATION AUDIT{' (CI MODE)' if ci_mode else ''}")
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

        # 4b. Numeric & 95% CI alignment against docs/facts.json + MovieLens/Phase10 baselines
        def _fmt_signed(v: float, decimals: int = 4) -> str:
            sign = "+" if v >= 0 else "-"
            return f"{sign}{fmt_dec(abs(v), decimals)}"

        def _fmt_ci(ci_pair, sep: str = ", ") -> str:
            lo, hi = float(ci_pair[0]), float(ci_pair[1])
            lo_s = f"-{fmt_dec(abs(lo), 4)}" if lo < 0 else fmt_dec(lo, 4)
            hi_s = f"-{fmt_dec(abs(hi), 4)}" if hi < 0 else fmt_dec(hi, 4)
            return f"[{lo_s}{sep}{hi_s}]"

        def _find_hint_line(lines, hint_keywords):
            for idx, ln in enumerate(lines, 1):
                if any(k in ln for k in hint_keywords):
                    return idx, ln.strip()[:120]
            return None, ""

        rec_eval = load_json("tests/baselines/recsys_eval.json")
        p10_eval = load_json("tests/baselines/phase10_eval.json")
        if rec_eval and p10_eval:
            cov = rec_eval["coverage"]
            tr_r = rec_eval["test_results"]
            tr_p = p10_eval["test_results"]
            pb_r = rec_eval["paired_bootstrap_1000"]
            pb_p = p10_eval["paired_bootstrap_1000"]
            dq = facts["dataset_quality"]
            mt = facts["bronze"]["media_type_counts"]

            mp10 = tr_r["most_popular_train_only"]["@10"]
            hy10 = tr_r["profile_hybrid_leak_free"]["@10"]
            tm10 = tr_p["profile_tmdb_logvc_bayes"]["@10"]
            kn10 = tr_p["item_knn_user_cf"]["@10"]
            d_tm_mp = pb_p["profile_tmdb_logvc_bayes__minus__most_popular_train_only"]["@10"]["ndcg"]
            d_kn_hy = pb_p["item_knn_user_cf__minus__profile_hybrid_leak_free"]["@10"]["ndcg"]
            d_hy_mp = pb_r["profile_hybrid_leak_free__minus__most_popular_train_only"]["@10"]["ndcg"]

            matched_movies_s = fmt_int(cov["movielens_matched_movies"])
            movie_cov_s = fmt_pct(cov["movie_coverage_pct"])
            matched_ratings_s = fmt_int(cov["movielens_matched_ratings"])
            rating_cov_s = fmt_pct(cov["rating_coverage_pct"])
            mp_ndcg = fmt_dec(mp10["ndcg"], 4)
            mp_hr = fmt_dec(mp10["hit_rate"], 4)
            hy_ndcg = fmt_dec(hy10["ndcg"], 4)
            tm_ndcg = fmt_dec(tm10["ndcg"], 4)
            tm_hr = fmt_dec(tm10["hit_rate"], 4)
            tm_cov = fmt_pct(tm10["catalog_coverage"] * 100.0)
            kn_ndcg = fmt_dec(kn10["ndcg"], 4)
            dup_ci_titles = fmt_int(dq["duplicate_titles_case_insensitive_count"])
            dup_ci_aff = fmt_int(dq["duplicate_movies_case_insensitive_affected"])
            dup_ci_pct = fmt_pct(dq["duplicate_movies_case_insensitive_pct"])
            n_movie = fmt_int(mt["movie"])
            n_tv = fmt_int(mt["tv"])

            numeric_expectations = {
                "README.md": [
                    (tm_ndcg, ["NDCG@10", "/api/recommend/personal"]),
                    (mp_ndcg, ["most_popular_train_only"]),
                    (tm_cov, ["độ phủ", "/api/recommend/personal"]),
                    (n_movie, ["15.871", "phim điện ảnh"]),
                    (n_tv, ["15.871", "phim bộ TV"]),
                ],
                "docs/LIMITATIONS.md": [
                    (matched_movies_s, ["9.724", "khớp"]),
                    (movie_cov_s, ["9.724", "khớp"]),
                    (matched_ratings_s, ["100.836"]),
                    (rating_cov_s, ["100.836"]),
                    (f"{mp_ndcg} {_fmt_ci(mp10['ndcg_ci95'], ', ')}", ["most_popular_train_only"]),
                    (f"{mp_hr} {_fmt_ci(mp10['hit_rate_ci95'], ', ')}", ["most_popular_train_only"]),
                    (f"{hy_ndcg} {_fmt_ci(hy10['ndcg_ci95'], ', ')}", ["profile_hybrid_leak_free"]),
                    (_fmt_signed(d_hy_mp["mean_diff"], 4), ["profile_hybrid_leak_free"]),
                    (f"{tm_ndcg} {_fmt_ci(tm10['ndcg_ci95'], ', ')}", ["0,50/0,25/0,25"]),
                    (f"{tm_hr} {_fmt_ci(tm10['hit_rate_ci95'], ', ')}", ["0,50/0,25/0,25"]),
                    (f"{_fmt_signed(d_tm_mp['mean_diff'], 4)} {_fmt_ci(d_tm_mp['ci95'], ', ')}", ["0,50/0,25/0,25"]),
                    (f"{kn_ndcg} {_fmt_ci(kn10['ndcg_ci95'], ', ')}", ["item_knn_user_cf"]),
                    (f"{_fmt_signed(d_kn_hy['mean_diff'], 4)} {_fmt_ci(d_kn_hy['ci95'], ', ')}", ["item_knn_user_cf"]),
                    (dup_ci_titles, ["Không phân biệt chữ hoa"]),
                    (dup_ci_aff, ["Không phân biệt chữ hoa"]),
                    (dup_ci_pct, ["Không phân biệt chữ hoa"]),
                    (n_movie, ["phim điện ảnh"]),
                    (n_tv, ["phim bộ TV"]),
                ],
                "CHANGELOG.md": [
                    (matched_movies_s, ["Độ phủ khớp nối"]),
                    (movie_cov_s, ["Độ phủ khớp nối"]),
                    (matched_ratings_s, ["Độ phủ khớp nối"]),
                    (rating_cov_s, ["Độ phủ khớp nối"]),
                    (f"{mp_ndcg} {_fmt_ci(mp10['ndcg_ci95'], '; ')}", ["most_popular_train_only"]),
                    (f"{mp_hr} {_fmt_ci(mp10['hit_rate_ci95'], '; ')}", ["most_popular_train_only"]),
                    (f"{tm_ndcg} {_fmt_ci(tm10['ndcg_ci95'], '; ')}", ["/api/recommend/personal"]),
                    (f"{tm_hr} {_fmt_ci(tm10['hit_rate_ci95'], '; ')}", ["/api/recommend/personal"]),
                    (f"{_fmt_signed(d_tm_mp['mean_diff'], 4)} {_fmt_ci(d_tm_mp['ci95'], '; ')}", ["/api/recommend/personal"]),
                    (f"{hy_ndcg} {_fmt_ci(hy10['ndcg_ci95'], '; ')}", ["profile_hybrid_leak_free"]),
                    (f"{kn_ndcg} {_fmt_ci(kn10['ndcg_ci95'], '; ')}", ["item_knn_user_cf"]),
                    (f"{_fmt_signed(d_kn_hy['mean_diff'], 4)} {_fmt_ci(d_kn_hy['ci95'], '; ')}", ["item_knn_user_cf"]),
                ],
                "docs/THIET_KE_KY_THUAT_KHOA_LUAN.md": [
                    (tm_ndcg, ["/api/recommend/personal"]),
                    (mp_ndcg, ["most_popular_train_only"]),
                    (tm_cov, ["/api/recommend/personal"]),
                    (kn_ndcg, ["item_knn_user_cf"]),
                    (hy_ndcg, ["item_knn_user_cf", "bản lai"]),
                    (f"{_fmt_signed(d_kn_hy['mean_diff'], 4)} {_fmt_ci(d_kn_hy['ci95'], ', ')}", ["item_knn_user_cf"]),
                ],
                "docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md": [
                    (tm_ndcg, ["/api/recommend/personal"]),
                    (mp_ndcg, ["most_popular_train_only"]),
                    (tm_cov, ["/api/recommend/personal"]),
                ],
            }

            print("-" * 76)
            print("NUMERIC & 95% CI ALIGNMENT CHECK (vs facts.json / eval baselines):")
            for rel_doc, checks in numeric_expectations.items():
                full_doc = os.path.join(PROJECT_ROOT, rel_doc)
                if not os.path.exists(full_doc):
                    issues.append(f"[NUMERIC MISSING] {rel_doc} not found")
                    continue
                text = open(full_doc, "r", encoding="utf-8").read()
                lines = text.splitlines()
                doc_errs = []
                for expected_tok, hints in checks:
                    if expected_tok not in text:
                        ln_no, snippet = _find_hint_line(lines, hints)
                        loc = f"{rel_doc}:{ln_no}" if ln_no else rel_doc
                        msg = f"[NUMERIC/CI MISMATCH] {loc}: expected '{expected_tok}' from facts.json/eval baselines"
                        if snippet:
                            msg += f" | line: {snippet}"
                        doc_errs.append(msg)
                        issues.append(msg)
                if not doc_errs:
                    print(f"  [OK]   {rel_doc}: All {len(checks)} numeric/CI assertions matched")
                else:
                    for e in doc_errs:
                        print(f"  [FAIL] {e}")

        # 4c. Unit test count check (README.md & CHANGELOG.md vs live unittest discovery) + forbidden legacy tag
        import unittest as _unittest

        discovered_count = _unittest.TestLoader().discover(
            os.path.join(PROJECT_ROOT, "tests"), pattern="test_*.py"
        ).countTestCases()
        expected_test_tok = f"{discovered_count} unit tests"
        print("-" * 76)
        print(f"UNIT TEST COUNT & LEGACY TAG CHECK (discovered={discovered_count}):")
        for td in ("README.md", "CHANGELOG.md"):
            td_path = os.path.join(PROJECT_ROOT, td)
            td_txt = open(td_path, "r", encoding="utf-8").read()
            if expected_test_tok not in td_txt:
                msg = f"[TEST COUNT MISMATCH] {td}: expected '{expected_test_tok}' (actual unittest count={discovered_count})"
                issues.append(msg)
                print(f"  [FAIL] {msg}")
            else:
                print(f"  [OK]   {td}: matches '{expected_test_tok}'")

        legacy_tag = "TL" + "CN"
        legacy_targets = DOC_FILES + AUXILIARY_DOCS + [
            "requirements.txt",
            ".agents/skills/qa-thesis-auditor/scripts/audit_project_sync.py",
        ]
        for rel_t in legacy_targets:
            full_t = os.path.join(PROJECT_ROOT, rel_t)
            if not os.path.exists(full_t):
                continue
            txt_t = open(full_t, "r", encoding="utf-8").read()
            if legacy_tag in txt_t:
                msg = f"[LEGACY TAG] {rel_t} still contains forbidden tag '{legacy_tag}'"
                issues.append(msg)
                print(f"  [FAIL] {msg}")
        print(f"  [OK]   Legacy tag '{legacy_tag}' scan completed across {len(legacy_targets)} files")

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
                if rec_eval and p10_eval:
                    for tok in (tm_ndcg, mp_ndcg, tm_cov):
                        if tok not in docx_text:
                            docx_missing.append(tok)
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
