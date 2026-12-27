"""
Deterministic Markdown Auto-Block Synchronizer.
Reads docs/facts.json and renders all <!-- AUTO:BEGIN <NAME> --> ... <!-- AUTO:END <NAME> -->
blocks in README.md and docs/THIET_KE_KY_THUAT_KHOA_LUAN.md using consistent Vietnamese
number formatting (15.871, 80,40%, 0,9061).

Also provides verify_auto_blocks() for audit_project_sync.py to detect any drift.
"""

import json
import os
import re
from typing import Dict, List, Tuple

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FACTS_PATH = os.path.join(PROJECT_ROOT, "docs", "facts.json")


def fmt_int(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def fmt_dec(val: float, decimals: int = 2) -> str:
    s = f"{float(val):,.{decimals}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def fmt_pct(ratio_or_pct: float, is_ratio: bool = False, decimals: int = 2) -> str:
    v = float(ratio_or_pct) * 100.0 if is_ratio else float(ratio_or_pct)
    return f"{fmt_dec(v, decimals)}%"


def load_facts() -> dict:
    with open(FACTS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def render_blocks(facts: dict) -> Dict[str, str]:
    b = facts["bronze"]
    bt = b["tables"]
    s = facts["silver"]
    st = s["tables"]
    g = facts["gold"]
    dq = facts["dataset_quality"]
    rec = facts["recommender"]
    sent = facts["sentiment"]
    ct = sent["clean_test"]
    ft = sent["full_test"]
    cv_b = sent["cv_5x3_variant_b_clean"]
    lat = facts["serving_latency"]
    ic = lat["in_container_http"]
    wh = lat["windows_host_via_wsl2_http"]
    inter = lat["recommender_interleaved_200"]

    blocks: Dict[str, str] = {}

    blocks["README_METRICS"] = "\n".join([
        f"- **Bronze Layer (`data/raw/bronze_manifest.json` — {fmt_int(b['total_records'])} bản ghi thô trên 6 bảng)**:",
        f"  - `movies_metadata`: {fmt_int(bt['movies_metadata']['row_count'])} bản ghi ({bt['movies_metadata']['col_count']} cột, {fmt_dec(bt['movies_metadata']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['movies_metadata']['csv_size_kb'])} KB CSV).",
        f"  - `credits`: {fmt_int(bt['credits']['row_count'])} bản ghi ({bt['credits']['col_count']} cột, {fmt_dec(bt['credits']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['credits']['csv_size_kb'])} KB CSV).",
        f"  - `keywords`: {fmt_int(bt['keywords']['row_count'])} bản ghi ({bt['keywords']['col_count']} cột, {fmt_dec(bt['keywords']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['keywords']['csv_size_kb'])} KB CSV).",
        f"  - `links` & `ratings` *(dữ liệu giả lập tương thích lược đồ, không dùng ở Silver/Gold)*: cùng {fmt_int(bt['links']['row_count'])} bản ghi.",
        f"  - `reviews`: {fmt_int(bt['reviews']['row_count'])} bản ghi ({bt['reviews']['col_count']} cột, {fmt_dec(bt['reviews']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['reviews']['csv_size_kb'])} KB CSV).",
        f"  - Tổng dung lượng Bronze: **{fmt_dec(b['total_parquet_mb'])} MB** Parquet Snappy so với **{fmt_dec(b['total_csv_mb'])} MB** CSV (tiết kiệm **{fmt_pct(b['parquet_savings_pct'])}**).",
        f"- **Silver Layer (`data/silver/silver_manifest.json` — {fmt_int(s['total_records'])} bản ghi sạch trên 4 bảng)**:",
        f"  - `silver_movies` ({fmt_int(st['silver_movies']['row_count'])} dòng, {st['silver_movies']['col_count']} cột, {fmt_dec(st['silver_movies']['file_size_kb'])} KB), `silver_credits` ({st['silver_credits']['col_count']} cột, {fmt_dec(st['silver_credits']['file_size_kb'])} KB), `silver_keywords` ({st['silver_keywords']['col_count']} cột, {fmt_dec(st['silver_keywords']['file_size_kb'])} KB).",
        f"  - `silver_reviews`: {fmt_int(s['reviews_total'])} dòng ({st['silver_reviews']['col_count']} cột, {fmt_dec(st['silver_reviews']['file_size_kb'])} KB), gồm **{fmt_int(s['reviews_rated'])}** bài có điểm ({fmt_int(s['reviews_positive'])} dương ≈ {fmt_pct(s['reviews_positive_pct'], decimals=1)} / {fmt_int(s['reviews_negative'])} âm ≈ {fmt_pct(s['reviews_negative_pct'], decimals=1)}) và **{fmt_int(s['reviews_unlabeled'])}** bài `unlabeled` (thiếu điểm người dùng từ TMDb).",
        f"  - Tổng dung lượng Silver: **{fmt_dec(s['total_parquet_mb'])} MB** Parquet so với **{fmt_dec(s['total_csv_mb'])} MB** CSV (tiết kiệm **{fmt_pct(s['parquet_savings_pct'])}**).",
        f"- **Gold Layer & Machine Learning (`data/gold/gold_manifest.json`, `models/sentiment_metrics.json`)**:",
        f"  - `gold_movies_features.parquet`: **{fmt_int(g['row_count'])}** bộ phim × **{g['col_count']}** cột ({fmt_dec(g['parquet_size_kb'])} KB ≈ {fmt_dec(g['parquet_size_mb'])} MB Parquet / {fmt_dec(g['csv_size_mb'])} MB CSV, tỷ lệ rỗng `metadata_soup`: **0,0%**).",
        f"  - **Content-Based Recommender**: TF-IDF {fmt_int(rec['vocab_size'])} đặc trưng, ma trận thưa CSR `{fmt_int(rec['catalog_size'])} × {fmt_int(rec['vocab_size'])}` chiếm **{fmt_dec(rec['csr_total_mib'])} MiB** (`data` {fmt_dec(rec['csr_data_mib'])} MiB + `indices` {fmt_dec(rec['csr_indices_mib'])} MiB + `indptr` {fmt_dec(rec['csr_indptr_mib'], 3)} MiB; cộng thêm `_tfidf_T` lúc phục vụ tổng ~**{fmt_dec(rec['serving_both_csr_mib'])} MiB**), tiết kiệm **{fmt_pct(rec['csr_vs_dense_nv_savings_pct'])}** so với ma trận dày {fmt_dec(rec['dense_nv_gib'])} GiB. Độ trễ đo trong container Docker (`localhost:5000`, 100 lần sau 5 warmup): tính toán Recommender **{fmt_dec(ic['recommend_internal_median_ms'], 1)} ms** (p95 **{fmt_dec(ic['recommend_internal_p95_ms'], 1)} ms**), toàn HTTP `/api/recommend` **{fmt_dec(ic['recommend_http_median_ms'], 1)} ms** (p95 **{fmt_dec(ic['recommend_http_p95_ms'], 1)} ms**); benchmark xen kẽ 200 lần giảm từ **{fmt_dec(inter['old_median_ms'], 1)} ms → {fmt_dec(inter['new_median_ms'], 1)} ms** (nhanh gấp **{fmt_dec(inter['speedup_median_x'], 1)}×**).",
        f"  - **Sentiment Classifier (Biến thể B — giữ 11 từ phủ định, bỏ nhãn không đáng tin khỏi train)**: lọc `word_count >= 10` còn **{fmt_int(sent['total_reviews_ge10_words'])}** bài (`total_reviews` trong JSON); huấn luyện trên **{fmt_int(sent['train_samples_clean'])}** mẫu sạch (bỏ {fmt_int(sent['dropped_samples_train'])} mẫu không đáng tin). Trên **tập test sạch ({fmt_int(ct['samples'])} mẫu)**: Accuracy **{fmt_pct(ct['accuracy'], True)}**, Balanced Accuracy **{fmt_pct(ct['balanced_accuracy'], True)}**, Macro F1 **{fmt_pct(ct['macro_f1'], True)}**, ROC-AUC **{fmt_dec(ct['roc_auc'], 4)}**, F1 lớp âm **{fmt_pct(ct['negative_class']['f1_score'], True)}**. Trên **tập test đầy đủ ({fmt_int(ft['samples'])} mẫu)**: Macro F1 **{fmt_pct(ft['macro_f1'], True)}**, ROC-AUC **{fmt_dec(ft['roc_auc'], 4)}**. Kiểm định chéo **5 fold × 3 lần lặp** trên tập sạch: Accuracy **{fmt_dec(cv_b['accuracy']['mean'], 4)} ± {fmt_dec(cv_b['accuracy']['std'], 4)}**, Macro F1 **{fmt_dec(cv_b['macro_f1']['mean'], 4)} ± {fmt_dec(cv_b['macro_f1']['std'], 4)}**, Balanced Accuracy **{fmt_dec(cv_b['balanced_accuracy']['mean'], 4)} ± {fmt_dec(cv_b['balanced_accuracy']['std'], 4)}**, ROC-AUC **{fmt_dec(cv_b['roc_auc']['mean'], 4)} ± {fmt_dec(cv_b['roc_auc']['std'], 4)}**.",
        f"  - **Độ trễ Serving API (trong container Docker, Gunicorn 1 worker × 4 threads)**: `/api/search` **{fmt_dec(ic['search_http_median_ms'], 1)} ms** (p95 {fmt_dec(ic['search_http_p95_ms'], 1)} ms), `/api/sentiment` **{fmt_dec(ic['sentiment_http_median_ms'], 1)} ms** (p95 {fmt_dec(ic['sentiment_http_p95_ms'], 1)} ms).",
    ])

    v2 = facts.get("v2_product", {})
    if v2:
        db_b = v2["duckdb_delta_benchmark"]
        eng = db_b.get("engines", {})
        pd_med = eng.get("pandas", {}).get("median_sec", db_b["pandas"]["silver_sec"])
        dn_med = eng.get("duckdb_no_delta", {}).get("median_sec", db_b.get("duckdb_no_delta", {}).get("silver_sec", 0.0))
        dd_med = eng.get("duckdb_with_delta", {}).get("median_sec", db_b["duckdb_delta"]["silver_sec"])
        ml_ev = v2["movielens_eval"]
        ml_cov = ml_ev["coverage"]
        ml_t10 = ml_ev["test_at_10"]
        p10 = ml_ev.get("phase10_item_knn_and_ablation", {})
        p10_t10 = p10.get("test_at_10", {})
        d_st = v2["docker_production_stats"]
        d_lat = d_st["in_container_http_benchmark"]
        blocks["README_V2_HIGHLIGHTS"] = "\n".join([
            f"- **Nền tảng DuckDB + Delta Lake (`--engine duckdb`)**: Benchmark xen kẽ 5 lần cùng phiên (15.871 phim + 14.618 review): Pandas trung vị **{fmt_dec(pd_med, 2)} s** (`{fmt_dec(eng.get('pandas', {}).get('min_sec', pd_med), 2)}–{fmt_dec(eng.get('pandas', {}).get('max_sec', pd_med), 2)} s`), DuckDB không Delta **{fmt_dec(dn_med, 2)} s** (`{fmt_dec(eng.get('duckdb_no_delta', {}).get('min_sec', dn_med), 2)}–{fmt_dec(eng.get('duckdb_no_delta', {}).get('max_sec', dn_med), 2)} s`), DuckDB + Delta **{fmt_dec(dd_med, 2)} s** (`{fmt_dec(eng.get('duckdb_with_delta', {}).get('min_sec', dd_med), 2)}–{fmt_dec(eng.get('duckdb_with_delta', {}).get('max_sec', dd_med), 2)} s`); giữ **100% parity** (`MD5 metadata_soup = {db_b['duckdb_delta']['metadata_soup_md5_sorted_id']}`). Các khoảng min–max giữa Pandas và DuckDB không Delta chồng nhau nên **không phân biệt được tốc độ**, còn Delta có xu hướng chậm hơn. DuckDB/Delta được chọn vì **SQL (34/42 cột Silver = 81,0% SQL thuần; 8/42 cột = 19,0% UDF Python phẳng hóa JSON), ACID `MERGE` và Time Travel (không cần JVM)** — không vì nhanh hơn. `duckdb`/`deltalake` chỉ nằm trong `requirements.txt`, không đưa vào ảnh Docker phục vụ.",
            f"- **Đánh giá Ngoại tuyến MovieLens (`ml-latest-small`, 600 user, 60/20/20 theo thời gian)**: Khớp **{fmt_int(ml_cov['movielens_matched_movies'])}/{fmt_int(ml_cov['movielens_total_movies'])}** phim ({fmt_pct(ml_cov['movie_coverage_pct'])}) và **{fmt_int(ml_cov['movielens_matched_ratings'])}/{fmt_int(ml_cov['movielens_total_ratings'])}** lượt đánh giá ({fmt_pct(ml_cov['rating_coverage_pct'])}). Hai baseline phổ biến: `most_popular` (theo `vote_count` TMDb, NDCG@10 `{fmt_dec(ml_t10['most_popular']['ndcg'], 4)}`) và `most_popular_train_only` (đếm lượt đánh giá tập train, không rò rỉ, NDCG@10 `{fmt_dec(ml_t10['most_popular_train_only']['ndcg'], 4)}`, độ phủ `{fmt_pct(ml_t10['most_popular_train_only']['catalog_coverage'], True)}`). Mốc tham chiếu lọc cộng tác `item_knn_user_cf` đạt **{fmt_dec(p10_t10['item_knn_user_cf']['ndcg'], 4)}** (gấp ~3× TF-IDF thuần `{fmt_dec(ml_t10['tfidf_user_profile_pure_cosine']['ndcg'], 4)}`, nhưng không khác bản lai không rò rỉ `{fmt_dec(ml_t10['profile_hybrid_leak_free']['ndcg'], 4)}` có ý nghĩa). Tách trọng số theo bài toán: `/api/recommend/<id>` giữ **`0,90 / 0,08 / 0,02`** (phim tương tự); `/api/recommend/personal` dùng **`0,50 / 0,25 / 0,25`** (TMDb Bayesian + `log1p(vote_count)`, đạt NDCG@10 `{fmt_dec(p10_t10['profile_tmdb_logvc_bayes']['ndcg'], 4)}`, **tương đương** `most_popular_train_only` về độ chính xác, độ phủ `{fmt_pct(p10_t10['profile_tmdb_logvc_bayes']['catalog_coverage'], True)}`, đa dạng `{fmt_dec(p10_t10['profile_tmdb_logvc_bayes']['intra_list_diversity'], 4)}`, có ghi chú nguy cơ rò rỉ tích lũy — xem [docs/LIMITATIONS.md](docs/LIMITATIONS.md)).",
            f"- **Tài nguyên & Độ trễ Docker v2 (`{d_st['image']}`, {d_st['image_size']}, non-root `uid=1000`, đo ở phiên độc lập)**: RAM `docker stats` đạt **{d_st['docker_stats_idle'].split('|')[0].strip()}** lúc chờ và **{d_st['docker_stats_under_load_samples'][0].split('|')[0].strip()}** khi tải liên tục; đề xuất tối thiểu **{d_st['recommended_minimum_spec']['ram_mb']} MiB RAM / {d_st['recommended_minimum_spec']['vcpu']} vCPU**. Đo trong container ở phiên v2: Recommender tính toán **{fmt_dec(d_lat['recommend_internal_median_ms'], 2)} ms** (p95 {fmt_dec(d_lat['recommend_internal_p95_ms'], 2)} ms), `/api/recommend` HTTP **{fmt_dec(d_lat['recommend_http_median_ms'], 2)} ms** (p95 {fmt_dec(d_lat['recommend_http_p95_ms'], 2)} ms), `/api/search` **{fmt_dec(d_lat['search_http_median_ms'], 2)} ms**, `/api/sentiment` **{fmt_dec(d_lat['sentiment_http_median_ms'], 2)} ms** *(lưu ý: hai điều kiện đo độc lập, không phải tăng tốc thuật toán so với v1)*.",
        ])

    blocks["THIET_KE_BRONZE_STATS"] = "\n".join([
        f"6. **Thống kê hồ dữ liệu Bronze**: Tổng cộng **{fmt_int(b['total_records'])} bản ghi thô** được bảo toàn trên {b['total_tables']} bảng dữ liệu, đồng bộ song song ở hai định dạng Parquet Snappy và CSV với các số liệu chính xác trên đĩa (`data/raw/bronze_manifest.json`):",
        f"   - `movies_metadata`: {fmt_int(bt['movies_metadata']['row_count'])} bản ghi, {bt['movies_metadata']['col_count']} cột ({fmt_dec(bt['movies_metadata']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['movies_metadata']['csv_size_kb'])} KB CSV).",
        f"   - `credits`: {fmt_int(bt['credits']['row_count'])} bản ghi, {bt['credits']['col_count']} cột ({fmt_dec(bt['credits']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['credits']['csv_size_kb'])} KB CSV).",
        f"   - `keywords`: {fmt_int(bt['keywords']['row_count'])} bản ghi, {bt['keywords']['col_count']} cột ({fmt_dec(bt['keywords']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['keywords']['csv_size_kb'])} KB CSV).",
        f"   - `links`: {fmt_int(bt['links']['row_count'])} bản ghi, {bt['links']['col_count']} cột ({fmt_dec(bt['links']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['links']['csv_size_kb'])} KB CSV) *(dữ liệu giả lập tương thích lược đồ MovieLens)*.",
        f"   - `ratings`: {fmt_int(bt['ratings']['row_count'])} bản ghi, {bt['ratings']['col_count']} cột ({fmt_dec(bt['ratings']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['ratings']['csv_size_kb'])} KB CSV) *(dữ liệu giả lập, không dùng ở Silver/Gold)*.",
        f"   - `reviews`: {fmt_int(bt['reviews']['row_count'])} bản ghi, {bt['reviews']['col_count']} cột ({fmt_dec(bt['reviews']['parquet_size_kb'])} KB Parquet / {fmt_dec(bt['reviews']['csv_size_kb'])} KB CSV).",
        f"   - **Tổng dung lượng lưu trữ**: Parquet đạt **{fmt_dec(b['total_parquet_kb'])} KB** (~{fmt_dec(b['total_parquet_mb'])} MB); CSV đạt **{fmt_dec(b['total_csv_kb'])} KB** (~{fmt_dec(b['total_csv_mb'])} MB). Định dạng Parquet nén Snappy giúp tiết kiệm **{fmt_pct(b['parquet_savings_pct'])}** dung lượng đĩa so với CSV thuần.",
    ])

    blocks["THIET_KE_GOLD_STATS"] = "\n".join([
        f"2. **Quy mô Feature Store**: Bảng đặc trưng `gold_movies_features.parquet` chứa chính xác **{fmt_int(g['row_count'])} bộ phim** và **{g['col_count']} thuộc tính**, dung lượng **{fmt_dec(g['parquet_size_kb'])} KB** (~{fmt_dec(g['parquet_size_mb'])} MB Parquet / {fmt_dec(g['csv_size_mb'])} MB CSV, tiết kiệm {fmt_pct(g['parquet_savings_pct'])}), tỷ lệ rỗng của `metadata_soup` đạt **0,0%** ({fmt_int(g['row_count'])}/{fmt_int(g['row_count'])} bản ghi hợp lệ).",
    ])

    blocks["THIET_KE_CSR_MEMORY"] = "\n".join([
        f"Ma trận đặc trưng TF-IDF kích thước $({fmt_int(rec['catalog_size'])} \\times {fmt_int(rec['vocab_size'])})$ có **{fmt_int(rec['nnz'])}** phần tử khác 0 (mật độ {fmt_dec(rec['density_pct'], 4)}%), được lưu dưới cấu trúc nén Compressed Sparse Row (CSR Matrix) gồm ba mảng:",
        f"- `data` (float64): **{fmt_dec(rec['csr_data_mib'])} MiB**",
        f"- `indices` (int32): **{fmt_dec(rec['csr_indices_mib'])} MiB**",
        f"- `indptr` (int32): **{fmt_dec(rec['csr_indptr_mib'], 3)} MiB**",
        f"- **Tổng dung lượng ma trận CSR $M$**: **{fmt_dec(rec['csr_total_mib'])} MiB**, tiết kiệm **{fmt_pct(rec['csr_vs_dense_nv_savings_pct'])}** so với ma trận dày đặc `float64` kích thước $N \\times V$ (**{fmt_dec(rec['dense_nv_gib'])} GiB**). (Lưu ý: hệ thống không dựng ma trận tương đồng đầy đủ $N \\times N$ kích thước ${fmt_int(rec['catalog_size'])}^2$ vốn tốn **{fmt_dec(rec['dense_nn_similarity_gib'])} GiB**.)",
        f"- **Tối ưu truy vấn thời gian thực**: Trong `__init__`, `MovieRecommender` tính sẵn chuyển vị CSR `_tfidf_T = tfidf_matrix.T.tocsr()` (**{fmt_dec(rec['csr_transpose_total_mib'])} MiB**, không lưu vào tệp `.joblib`), đưa tổng RAM hai ma trận thưa lúc phục vụ lên ~**{fmt_dec(rec['serving_both_csr_mib'])} MiB**. Khi truy vấn, phép nhân thưa `tfidf_matrix[idx].dot(_tfidf_T)` kết hợp `np.argpartition` giảm độ trễ tính toán trung vị từ **{fmt_dec(inter['old_median_ms'], 1)} ms** xuống **{fmt_dec(inter['new_median_ms'], 1)} ms** (benchmark xen kẽ 200 lần, nhanh gấp **{fmt_dec(inter['speedup_median_x'], 1)}×**); đo trong container Docker đạt **{fmt_dec(ic['recommend_internal_median_ms'], 1)} ms** tính toán (p95 **{fmt_dec(ic['recommend_internal_p95_ms'], 1)} ms**) và **{fmt_dec(ic['recommend_http_median_ms'], 1)} ms** toàn HTTP (p95 **{fmt_dec(ic['recommend_http_p95_ms'], 1)} ms**).",
    ])

    cm = ct["confusion_matrix"]
    test_neg_total = int(cm["true_negative"]) + int(cm["false_positive"])
    test_pos_total = int(cm["false_negative"]) + int(cm["true_positive"])
    blocks["THIET_KE_SENTIMENT_METRICS"] = "\n".join([
        f"Tập dữ liệu sau lọc độ dài `word_count >= 10` gồm **{fmt_int(sent['total_reviews_ge10_words'])}** bài (`total_reviews`), chia phân tầng 80/20 (`random_state=42`) trước khi loại bỏ các mẫu thiếu điểm/không đáng tin (`{fmt_int(sent['dropped_samples_train'])}` mẫu ở tập train và `{fmt_int(sent['dropped_samples_test'])}` mẫu ở tập test sạch). Tập huấn luyện sạch còn **{fmt_int(sent['train_samples_clean'])}** mẫu gồm **{fmt_int(sent['train_pos'])}** bài tích cực (**{fmt_pct(sent['train_pos_pct'], decimals=1)}**) và **{fmt_int(sent['train_neg'])}** bài tiêu cực (**{fmt_pct(sent['train_neg_pct'], decimals=1)}**). Trọng số cân bằng lớp (`class_weight='balanced'`):",
        "$$W_c = \\frac{N_{\\text{total}}}{2 \\times N_c} \\quad (8)$$",
        f"$$\\implies W_{{\\text{{neg}}}} = \\frac{{{fmt_int(sent['train_samples_clean'])}}}{{2 \\times {fmt_int(sent['train_neg'])}}} \\approx {fmt_dec(sent['w_neg'], 3)}, \\quad W_{{\\text{{pos}}}} = \\frac{{{fmt_int(sent['train_samples_clean'])}}}{{2 \\times {fmt_int(sent['train_pos'])}}} \\approx {fmt_dec(sent['w_pos'], 3)}$$",
        "",
        "Hàm mất mát Binary Cross-Entropy có trọng số kết hợp điều chuẩn $L_2$ (chuẩn hóa trung bình theo $N$, tương đương mục tiêu $\\frac{1}{2}\\|\\mathbf{w}\\|_2^2 + C \\sum_i L_i$ của scikit-learn chia cho $C \\cdot N$) được tối ưu bằng giải thuật Quasi-Newton L-BFGS:",
        "$$\\mathcal{L}(\\mathbf{w}, b) = -\\frac{1}{N} \\sum_{i=1}^{N} \\left[ W_1 y_i \\ln(\\sigma(z_i)) + W_0 (1 - y_i) \\ln(1 - \\sigma(z_i)) \\right] + \\frac{1}{2 C N} \\|\\mathbf{w}\\|_2^2 \\quad (9)$$",
        "",
        f"#### C. Kết quả Nghiệm thu Định lượng — Biến thể B (Test sạch {fmt_int(ct['samples'])} mẫu, Test đầy đủ {fmt_int(ft['samples'])} mẫu, CV 5×3)",
        "",
        "| Chỉ số đo lường | Tập test sạch (chính, " + fmt_int(ct["samples"]) + " mẫu) | Tập test đầy đủ (phụ, " + fmt_int(ft["samples"]) + " mẫu) | CV 5 fold × 3 lần lặp (tập sạch) | Rào chắn hồi quy SLA |",
        "| :--- | :---: | :---: | :---: | :---: |",
        f"| **Accuracy** | **{fmt_pct(ct['accuracy'], True)}** | {fmt_pct(ft['accuracy'], True)} | `{fmt_dec(cv_b['accuracy']['mean'], 4)} ± {fmt_dec(cv_b['accuracy']['std'], 4)}` | `>= 0,83` |",
        f"| **Balanced Accuracy** | **{fmt_pct(ct['balanced_accuracy'], True)}** | {fmt_pct(ft['balanced_accuracy'], True)} | `{fmt_dec(cv_b['balanced_accuracy']['mean'], 4)} ± {fmt_dec(cv_b['balanced_accuracy']['std'], 4)}` | `>= 0,79` |",
        f"| **Macro F1-Score** | **{fmt_pct(ct['macro_f1'], True)}** | {fmt_pct(ft['macro_f1'], True)} | `{fmt_dec(cv_b['macro_f1']['mean'], 4)} ± {fmt_dec(cv_b['macro_f1']['std'], 4)}` | `>= 0,78` |",
        f"| **Weighted F1-Score** | **{fmt_pct(ct['weighted_f1'], True)}** | {fmt_pct(ft['weighted_f1'], True)} | — | — |",
        f"| **ROC-AUC Score** | **{fmt_dec(ct['roc_auc'], 4)}** | {fmt_dec(ft['roc_auc'], 4)} | `{fmt_dec(cv_b['roc_auc']['mean'], 4)} ± {fmt_dec(cv_b['roc_auc']['std'], 4)}` | `>= 0,89` |",
        "",
        f"**Chi tiết hiệu năng từng lớp trên tập test sạch ({fmt_int(ct['samples'])} mẫu):**",
        f"- **Lớp Tiêu cực (Negative — {fmt_int(test_neg_total)} mẫu test)**: Precision = **{fmt_pct(ct['negative_class']['precision'], True, 1)}** (`{fmt_dec(ct['negative_class']['precision'], 4)}`); Recall = **{fmt_pct(ct['negative_class']['recall'], True, 1)}** (`{fmt_int(cm['true_negative'])}/{fmt_int(test_neg_total)}`); F1-Score = **{fmt_pct(ct['negative_class']['f1_score'], True, 1)}** (`{fmt_dec(ct['negative_class']['f1_score'], 4)}`).",
        f"- **Lớp Tích cực (Positive — {fmt_int(test_pos_total)} mẫu test)**: Precision = **{fmt_pct(ct['positive_class']['precision'], True, 1)}** (`{fmt_dec(ct['positive_class']['precision'], 4)}`); Recall = **{fmt_pct(ct['positive_class']['recall'], True, 1)}** (`{fmt_int(cm['true_positive'])}/{fmt_int(test_pos_total)}`); F1-Score = **{fmt_pct(ct['positive_class']['f1_score'], True, 1)}** (`{fmt_dec(ct['positive_class']['f1_score'], 4)}`).",
        f"- **Ma trận nhầm lẫn (Clean Test)**: `TN = {fmt_int(cm['true_negative'])}`, `FP = {fmt_int(cm['false_positive'])}` (tổng {fmt_int(test_neg_total)} âm), `FN = {fmt_int(cm['false_negative'])}`, `TP = {fmt_int(cm['true_positive'])}` (tổng {fmt_int(test_pos_total)} dương).",
        f"- **Dung lượng tệp mô hình**: **{fmt_dec(sent['pipeline_size_kb'], 2)} KB** (`models/sentiment_pipeline.joblib`, `scikit-learn {facts['project']['sklearn_version']}`).",
    ])

    blocks["THIET_KE_SERVING_LATENCY"] = "\n".join([
        "Đo bằng kịch bản `tools/benchmark_api.py` (**100 lần gọi sau 5 lần khởi động**, máy khách Python chạy trực tiếp **bên trong container Docker** gọi `http://127.0.0.1:5000`, Gunicorn `1 worker × 4 threads`, `python:3.14-slim` trên Docker Desktop / Windows 11):",
        "",
        "| Endpoint / Hạng mục đo | Trung vị (median) | p95 | Ghi chú |",
        "| :--- | :---: | :---: | :--- |",
        f"| **Recommender tính toán (`query_latency_ms`)** | **{fmt_dec(ic['recommend_internal_median_ms'], 1)} ms** | **{fmt_dec(ic['recommend_internal_p95_ms'], 1)} ms** | Số chính kiểm định SLA `< 25 ms` |",
        f"| **`GET /api/recommend/155?top_k=10` (toàn HTTP)** | **{fmt_dec(ic['recommend_http_median_ms'], 1)} ms** | **{fmt_dec(ic['recommend_http_p95_ms'], 1)} ms** | Bao gồm HTTP + JSON serialization |",
        f"| **`GET /api/search?q=batman&limit=10` (toàn HTTP)** | **{fmt_dec(ic['search_http_median_ms'], 1)} ms** | **{fmt_dec(ic['search_http_p95_ms'], 1)} ms** | Tra cứu `_titles_lower` với `regex=False` |",
        f"| **`POST /api/sentiment` (toàn HTTP)** | **{fmt_dec(ic['sentiment_http_median_ms'], 1)} ms** | **{fmt_dec(ic['sentiment_http_p95_ms'], 1)} ms** | 1 lượt `predict_proba()` duy nhất |",
        "",
        f"*Ghi chú về chi phí chuyển cổng máy chủ Windows*: Khi gọi từ máy chủ Windows qua lớp chuyển cổng Docker Desktop (WSL2), trung vị tương đương ({fmt_dec(wh['recommend_http_median_ms'], 1)} ms / {fmt_dec(wh['search_http_median_ms'], 1)} ms / {fmt_dec(wh['sentiment_http_median_ms'], 1)} ms) nhưng đuôi p95 tăng lên {fmt_dec(wh['sentiment_http_p95_ms'], 1)}–{fmt_dec(wh['search_http_p95_ms'], 1)} ms do chi phí cầu nối mạng WSL2, không phản ánh năng lực xử lý thực của server.",
    ])

    return blocks


TARGET_FILES = [
    "README.md",
    "docs/THIET_KE_KY_THUAT_KHOA_LUAN.md",
]

_BLOCK_RE = re.compile(
    r"(<!-- AUTO:BEGIN ([A-Z0-9_]+) -->\r?\n)(.*?)(\r?\n?<!-- AUTO:END \2 -->)",
    re.DOTALL,
)


def sync_markdown_files(write: bool = True) -> Tuple[List[str], List[str]]:
    """
    Syncs all AUTO blocks in TARGET_FILES from docs/facts.json.
    Returns (updated_files, drift_messages).
    """
    facts = load_facts()
    blocks = render_blocks(facts)
    updated: List[str] = []
    drifts: List[str] = []

    for rel in TARGET_FILES:
        full = os.path.join(PROJECT_ROOT, rel)
        with open(full, "r", encoding="utf-8") as f:
            original = f.read()

        found_names = []

        def _repl(match):
            name = match.group(2)
            found_names.append(name)
            if name not in blocks:
                drifts.append(f"[AUTO BLOCK UNKNOWN] {rel}: unknown block '{name}'")
                return match.group(0)
            expected_body = blocks[name]
            current_body = match.group(3).replace("\r\n", "\n")
            if current_body != expected_body:
                drifts.append(f"[AUTO BLOCK DRIFT] {rel}: block '{name}' out of sync with docs/facts.json")
            return f"{match.group(1)}{expected_body}{match.group(4)}"

        new_content = _BLOCK_RE.sub(_repl, original)
        if not found_names:
            drifts.append(f"[AUTO BLOCK MISSING] {rel}: no AUTO:BEGIN/END blocks found")

        if write and new_content != original:
            with open(full, "w", encoding="utf-8", newline="\n") as f:
                f.write(new_content)
            updated.append(rel)

    return updated, drifts


if __name__ == "__main__":
    updated_files, drift_msgs = sync_markdown_files(write=True)
    if updated_files:
        print("Synchronized AUTO blocks in:", updated_files)
    else:
        print("All AUTO blocks already synchronized.")
