"""
Unified Progress Report Generator (DOCX & Markdown) from docs/facts.json.
Generates BOTH:
  - docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.docx
  - docs/BAO_CAO_TIEN_DO_DATA_PLATFORM.md
from a single shared data model sourced directly from docs/facts.json,
guaranteeing 100% numeric & formula consistency between Word and Markdown.
"""

import os
import sys
import json
from datetime import datetime

import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(DOCS_DIR, ".."))
if DOCS_DIR not in sys.path:
    sys.path.insert(0, DOCS_DIR)

from sync_docs import fmt_int, fmt_dec, fmt_pct, load_facts

OUT_DOCX = os.path.join(DOCS_DIR, "BAO_CAO_TIEN_DO_DATA_PLATFORM.docx")
OUT_MD = os.path.join(DOCS_DIR, "BAO_CAO_TIEN_DO_DATA_PLATFORM.md")


def _set_font(run, font_name="Calibri", size=10.5, bold=False, italic=False, color_rgb=(40, 40, 40)):
    run.font.name = font_name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = RGBColor(*color_rgb)


def _set_cell_bg(cell, fill_hex):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def _format_table(tbl, col_widths=None, header_bg="1B365D", alt_bg="F8FAFC", border_color="CBD5E1"):
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tblPr = tbl._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{border_color}"/>'
        f'<w:bottom w:val="single" w:sz="8" w:space="0" w:color="1B365D"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        f"</w:tblBorders>"
    )
    tblPr.append(borders)
    for r_idx, row in enumerate(tbl.rows):
        for c_idx, cell in enumerate(row.cells):
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            tcPr = cell._tc.get_or_add_tcPr()
            tcMar = OxmlElement("w:tcMar")
            for m, val in [("top", 90), ("bottom", 90), ("left", 110), ("right", 110)]:
                node = OxmlElement(f"w:{m}")
                node.set(qn("w:w"), str(val))
                node.set(qn("w:type"), "dxa")
                tcMar.append(node)
            tcPr.append(tcMar)
            if col_widths and c_idx < len(col_widths):
                cell.width = Inches(col_widths[c_idx])
            if r_idx == 0:
                _set_cell_bg(cell, header_bg)
                for p in cell.paragraphs:
                    for run in p.runs:
                        _set_font(run, size=9.5, bold=True, color_rgb=(255, 255, 255))
            elif r_idx % 2 == 0:
                _set_cell_bg(cell, alt_bg)


def build_report_data(facts: dict) -> dict:
    """Constructs the single shared content dictionary used for both DOCX and MD."""
    b = facts["bronze"]
    s = facts["silver"]
    g = facts["gold"]
    dq = facts["dataset_quality"]
    rec = facts["recommender"]
    sent = facts["sentiment"]
    ct = sent["clean_test"]
    ft = sent["full_test"]
    cv_b = sent["cv_5x3_variant_b_clean"]
    ic = facts["serving_latency"]["in_container_http"]
    wh = facts["serving_latency"]["windows_host_via_wsl2_http"]
    inter = facts["serving_latency"]["recommender_interleaved_200"]

    report_date = datetime.now().strftime("%d/%m/%Y")

    progress_rows = [
        ("1", "Data Ingestion (Batch & On-Demand)", "Ingestion / Bronze", "15%", "COMPLETED", "100%",
         f"{fmt_int(b['movies_count'])} phim, {fmt_int(b['reviews_count'])} review; 4 nhóm phân loại + 6 luồng nền; Schema Guard & log sanitization"),
        ("2", "Lakehouse Storage (Parquet Sync)", "Storage Layer", "15%", "COMPLETED", "100%",
         f"Đồng bộ CSV + Parquet Snappy cho Bronze/Silver/Gold (tiết kiệm {fmt_pct(b['parquet_savings_pct'])}–{fmt_pct(s['parquet_savings_pct'])})"),
        ("3", "Data Cleansing & Unlabeled Integrity", "Silver ETL", "15%", "COMPLETED", "100%",
         f"0% trùng lặp, phẳng hóa JSON, gắn cờ {fmt_int(s['reviews_unlabeled'])} review unlabeled ({fmt_int(s['reviews_rated'])} có điểm: {fmt_pct(s['reviews_positive_pct'], decimals=1)}/{fmt_pct(s['reviews_negative_pct'], decimals=1)})"),
        ("4", "Gold Feature Store (Metadata Soup V2)", "Gold Layer", "15%", "COMPLETED", "100%",
         f"{fmt_int(g['row_count'])} phim × {g['col_count']} cột ({fmt_dec(g['parquet_size_mb'])} MB Parquet); 0,0% null metadata_soup"),
        ("5", "Machine Learning (Recommender & Sentiment B)", "AI / Models", "20%", "COMPLETED", "100%",
         f"Recommender {fmt_dec(ic['recommend_internal_median_ms'], 1)} ms (CSR {fmt_dec(rec['csr_total_mib'])} MiB); Sentiment B Macro F1 {fmt_pct(ct['macro_f1'], True)} / CV {fmt_dec(cv_b['macro_f1']['mean'], 4)}"),
        ("6", "Serving REST API & Static Web UI", "Serving Tier", "10%", "COMPLETED", "100%",
         f"Flask + Gunicorn, 11 kiểm thử đơn vị (mock TMDb), Web UI tại /, JSON error handlers, cảnh báo < 10 từ"),
        ("7", "Containerization & MLOps (Docker)", "Deployment", "10%", "COMPLETED", "100%",
         f"Dockerfile {facts['project']['docker_base_image']}, non-root appuser (uid 1000), healthcheck urllib, mount ./data/raw"),
    ]

    storage_rows = [
        ("Bronze (Raw)", "6 bảng (movies_metadata, credits, keywords, links, ratings, reviews)", "Parquet + CSV",
         fmt_int(b["total_records"]), f"{b['tables']['movies_metadata']['col_count']} (movies)",
         f"{fmt_dec(b['total_parquet_mb'])} MB", f"{fmt_dec(b['total_csv_mb'])} MB", f"Tiết kiệm {fmt_pct(b['parquet_savings_pct'])}"),
        ("Silver (Clean)", "4 bảng (silver_movies, silver_credits, silver_keywords, silver_reviews)", "Parquet + CSV",
         fmt_int(s["total_records"]), f"{s['tables']['silver_movies']['col_count']} (movies)",
         f"{fmt_dec(s['total_parquet_mb'])} MB", f"{fmt_dec(s['total_csv_mb'])} MB", f"Tiết kiệm {fmt_pct(s['parquet_savings_pct'])}"),
        ("Gold (Features)", "gold_movies_features", "Parquet + CSV",
         fmt_int(g["row_count"]), str(g["col_count"]),
         f"{fmt_dec(g['parquet_size_mb'])} MB", f"{fmt_dec(g['csv_size_mb'])} MB", f"Tiết kiệm {fmt_pct(g['parquet_savings_pct'])}"),
    ]

    ml_rows = [
        ("Content-Based Recommender", "TF-IDF (20.000 từ) + CSR M & M.T + argpartition",
         f"{fmt_int(g['row_count'])} phim (0,0% null soup)",
         f"CSR {fmt_dec(rec['csr_total_mib'])} MiB (serving ~{fmt_dec(rec['serving_both_csr_mib'])} MiB); tái xếp hạng 0,90/0,08/0,02",
         f"{fmt_dec(ic['recommend_internal_median_ms'], 1)} ms tính toán (p95 {fmt_dec(ic['recommend_internal_p95_ms'], 1)} ms); {fmt_dec(ic['recommend_http_median_ms'], 1)} ms HTTP",
         "PASSED"),
        ("Sentiment Classifier (Biến thể B)", "Negation-Preserving TF-IDF (10.000 từ) + Balanced LR",
         f"Train sạch {fmt_int(sent['train_samples_clean'])} | Test sạch {fmt_int(ct['samples'])} (Full {fmt_int(ft['samples'])})",
         f"Acc {fmt_pct(ct['accuracy'], True)} | BalAcc {fmt_pct(ct['balanced_accuracy'], True)} | Macro F1 {fmt_pct(ct['macro_f1'], True)} | ROC-AUC {fmt_dec(ct['roc_auc'], 4)} (CV 5×3 F1: {fmt_dec(cv_b['macro_f1']['mean'], 4)} ± {fmt_dec(cv_b['macro_f1']['std'], 4)})",
         f"{fmt_dec(ic['sentiment_http_median_ms'], 1)} ms HTTP (p95 {fmt_dec(ic['sentiment_http_p95_ms'], 1)} ms)",
         "PASSED"),
    ]

    troubleshooting_rows = [
        ("Lỗi ngắt dòng CSV trong Power BI",
         "Power BI Desktop báo lỗi cột khi đọc CSV thô",
         "Trường overview chứa ký tự \\r\\n khiến trình phân tích CSV ngắt dòng sai",
         "Chuẩn hóa Regex loại bỏ \\r\\n trong transform_silver.py và đọc trực tiếp tệp Silver Parquet Snappy"),
        ("Mất cân bằng nhãn & 1.074 review thiếu điểm",
         f"Tập có điểm lệch {fmt_pct(s['reviews_positive_pct'], decimals=1)} dương / {fmt_pct(s['reviews_negative_pct'], decimals=1)} âm; review thiếu điểm từng bị gán mặc định 7,0",
         "TMDb cho phép review không chấm sao; gán 7,0 làm nhiễu tập huấn luyện",
         f"Vá bronze_schema.py ghi rỗng; Silver gắn unlabeled ({fmt_int(s['reviews_unlabeled'])} dòng); Biến thể B loại khỏi train & dùng class_weight='balanced' (Recall lớp âm {fmt_pct(ct['negative_class']['recall'], True, 1)})"),
        ("Bộ nhớ ma trận & độ trễ CSR×CSC",
         f"Ma trận dày N×V tốn {fmt_dec(rec['dense_nv_gib'])} GiB; nhân t[idx].dot(t.T) tốn ~{fmt_dec(inter['old_median_ms'], 1)} ms",
         "t.T ở dạng CSC gây phép nhân CSR×CSC chậm",
         f"Dùng SciPy CSR ({fmt_dec(rec['csr_total_mib'])} MiB, tiết kiệm {fmt_pct(rec['csr_vs_dense_nv_savings_pct'])}) + tính sẵn _tfidf_T trong __init__ (~{fmt_dec(rec['serving_both_csr_mib'])} MiB) + np.argpartition, giảm còn {fmt_dec(inter['new_median_ms'], 1)} ms ({fmt_dec(inter['speedup_median_x'], 1)}×)"),
        ("Bảo mật & đóng gói Docker Serving",
         "Flask dev server, chạy bằng root, thiếu regex=False ở /api/search, nguy cơ lộ api_key trong log",
         "Cấu hình nguyên mẫu ban đầu chưa tối ưu cho production",
         f"Chuyển sang Gunicorn (1w×4t), {facts['project']['docker_base_image']}, non-root uid 1000, regex=False, sanitize_log_message(), 11 kiểm thử API"),
    ]

    formula_table = [
        ("CT (1)", "Metadata Soup V2", "Soup = 2×Overview ∪ 2×Genres ∪ 3×Keywords ∪ 2×Director ∪ Cast ∪ Writers",
         "src/pipeline/build_gold.py: build_gold_features()", "Lops et al. (2011) [2]"),
        ("CT (2–4)", "Sublinear TF-IDF", "TF = 1 + ln(count), IDF = ln((1+N)/(1+DF)) + 1, chuẩn L2",
         "src/models/train_recommendation.py: TfidfVectorizer()", "Salton & Buckley (1988) [1]"),
        ("CT (5)", "Cosine + Quality Boost V2", "FinalScore = 0,90×Sim + 0,08×NormRating + 0,02×NormPop",
         "src/models/train_recommendation.py: MovieRecommender.recommend()", "Pedregosa et al. (2011) [5]"),
        ("CT (6–7)", "Sigmoid Hypothesis", "P(y=1|x) = σ(w^T x + b) = 1 / (1 + e^-z)",
         "src/models/train_sentiment.py: LogisticRegression()", "Hosmer et al. (2013) [3]"),
        ("CT (8)", "Balanced Class Weights", f"W_c = N / (2 N_c) ⇒ W_neg = {fmt_dec(sent['w_neg'], 3)}, W_pos = {fmt_dec(sent['w_pos'], 3)}",
         "src/models/train_sentiment.py: class_weight='balanced'", "He & Garcia (2009) [4]"),
        ("CT (9)", "Weighted BCE + L2 Loss", "L(w,b) = -(1/N)Σ[W1 y ln(p) + W0 (1-y) ln(1-p)] + (1/(2CN))||w||^2",
         "src/models/train_sentiment.py: solver='lbfgs', C=1.0", "Nocedal & Wright (2006) [6]"),
    ]

    limitations = [
        ("Xung đột tựa đề (Title Collision)",
         f"Phát hiện {fmt_int(dq['duplicate_titles_count'])} tựa đề trùng lặp tác động {fmt_int(dq['duplicate_movies_affected'])} phim ({fmt_pct(dq['duplicate_movies_pct'])}). Chuẩn hóa khóa chính movieId số nguyên loại bỏ rủi ro xung đột ở endpoint gợi ý."),
        ("Giới hạn ngữ nghĩa tuyến tính (phủ định & mỉa mai)",
         f"Biến thể B đạt {sent['sentiment_scenarios_7']['variant_b']['correct']}/7 kịch bản khó và {sent['negation_suite_20']['variant_b']['correct']}/20 câu phủ định đơn giản (giữ 11 từ phủ định sửa đúng Câu 6 và nhóm phủ định âm 5/10 nhưng chuyển lỗi sang nhóm phủ định dương 2/10). Chưa xử lý được mỉa mai ẩn dụ và phủ định khoảng cách xa."),
        ("Mù tông màu & thể loại phụ (Interstellar / Inception)",
         "Interstellar (2014) vẫn gợi ý #1 là phim hài Ý Holiday on Mars (2020) (Sim 0,2675); Inception (2010) gợi ý 3 phim hoạt hình về giấc mơ (Dreambuilders, Twice Upon a Time, Little Nemo) do TF-IDF khớp từ khóa bề mặt."),
        ("Thiên kiến vùng miền & bão hòa popularity/100",
         f"Trọng số V2 (0,90/0,08/0,02) giúp Furies (2022) đứng #1 cho Furie (2019) (0,2701 > 0,2359 của The Furious 2026), nhưng chuẩn hóa popularity/100 bị bão hòa ở {fmt_int(dq['popularity_ge_100_count'])} phim ({fmt_pct(dq['popularity_ge_100_pct'])})."),
        ("Hạn chế dữ liệu, nhãn và phân hoạch",
         f"Nhãn cảm xúc suy từ ngưỡng rating >= 6,0 ({fmt_int(s['reviews_unlabeled'])} review unlabeled); chia train/test theo review chưa nhóm theo movieId; {fmt_int(dq['empty_keywords_count'])} phim ({fmt_pct(dq['empty_keywords_pct'])}) thiếu keywords; links.csv và ratings.csv là dữ liệu giả lập không dùng ở Silver/Gold."),
        ("Vận hành thời gian thực & hạ tầng mở rộng",
         "Phim mới từ Fast-Path trả recommendable=false và /api/recommend trả 404 NOT_IN_MODEL_YET (đã kiểm chứng chuyển sang 200 sau refresh_pipeline.py + hot reload với khóa tệp chống ghi chồng); /api/recommend/personal (0,50/0,25/0,25, TMDb Bayesian + log1p(vote_count)) đạt NDCG@10 = 0,0710, tương đương most_popular_train_only (0,0727, không vượt), khác ở độ phủ 5,23% vs 1,10% và đa dạng 0,9332 vs 0,9688 (còn nguy cơ rò rỉ tích lũy); chưa triển khai lọc cộng tác trên dữ liệu người dùng thật; docs/future/spark_session.py chỉ là cấu hình tham khảo; dữ liệu và poster chịu điều khoản TMDb."),
    ]

    references = [
        ("[1]", "Salton, G., & Buckley, C. (1988). Term-weighting approaches in automatic text retrieval. Information Processing & Management, 24(5), 513–523."),
        ("[2]", "Lops, P., De Gemmis, M., & Semeraro, G. (2011). Content-based recommender systems: State of the art and trends. In Recommender Systems Handbook (pp. 73–105). Springer."),
        ("[3]", "Hosmer Jr, D. W., Lemeshow, S., & Sturdivant, R. X. (2013). Applied Logistic Regression (3rd ed.). John Wiley & Sons."),
        ("[4]", "He, H., & Garcia, E. A. (2009). Learning from imbalanced data. IEEE Transactions on Knowledge and Data Engineering, 21(9), 1263–1284."),
        ("[5]", "Pedregosa, F., Varoquaux, G., Gramfort, A., et al. (2011). Scikit-learn: Machine learning in Python. Journal of Machine Learning Research, 12, 2825–2830."),
        ("[6]", "Nocedal, J., & Wright, S. (2006). Numerical Optimization (2nd ed.). Springer. (L-BFGS Algorithm, pp. 176–180)."),
        ("[7]", "Armbrust, M., Ghodsi, A., Xin, R., & Zaharia, M. (2021). Lakehouse: A new generation of open platforms that unify data warehousing and advanced analytics. CIDR 2021."),
        ("[8]", "Apache Arrow & Parquet Project. (2026). Apache Parquet Format Specification. Apache Software Foundation."),
        ("[9]", "The Movie Database (TMDb). (2026). TMDb API v3 Documentation. https://developer.themoviedb.org/docs."),
    ]

    return {
        "report_date": report_date,
        "facts": facts,
        "progress_rows": progress_rows,
        "storage_rows": storage_rows,
        "ml_rows": ml_rows,
        "troubleshooting_rows": troubleshooting_rows,
        "formula_table": formula_table,
        "limitations": limitations,
        "references": references,
    }


def write_markdown(data: dict) -> None:
    f = data["facts"]
    b, s, g = f["bronze"], f["silver"], f["gold"]
    rec, sent = f["recommender"], f["sentiment"]
    ct, ft = sent["clean_test"], sent["full_test"]
    cv_b = sent["cv_5x3_variant_b_clean"]
    ic = f["serving_latency"]["in_container_http"]
    wh = f["serving_latency"]["windows_host_via_wsl2_http"]
    cm = ct["confusion_matrix"]

    lines = [
        "# BÁO CÁO TIẾN ĐỘ DỰ ÁN DATA PLATFORM & AI",
        "### *Hệ thống Thu thập, Quản trị Dữ liệu Điện ảnh theo Kiến trúc Medallion và Học máy Phục vụ Gợi ý Phim*",
        "",
        "- **Cơ quan:** Trường Đại học Sư phạm Kỹ thuật TP. Hồ Chí Minh — Khoa Công nghệ Thông tin",
        "- **Bộ phận thực hiện:** Data Engineering & Machine Learning",
        f"- **Tác giả / Kỹ sư chính:** {f['project']['author']} (MSSV: {f['project']['student_id']})",
        f"- **Thời điểm báo cáo:** Cập nhật ngày **{data['report_date']}** *(Đồng bộ tự động từ `docs/facts.json`)*",
        "- **Trạng thái tổng thể:** **COMPLETED (Hoàn thành 100% 4 tầng kỹ thuật + Docker Serving + Kiểm thử)**",
        "",
        "---",
        "",
        "## CHƯƠNG I: BÁO CÁO TIẾN ĐỘ THỰC HIỆN VÀ NGHIỆM THU KỸ THUẬT",
        "",
        "### 1.1. Bảng Dashboard Theo dõi Tiến độ Toàn trình (Progress Dashboard)",
        "",
        "| STT | Hạng mục công việc | Tầng kiến trúc | Trọng số | Trạng thái | % Đạt | Nghiệm thu kỹ thuật |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :--- |",
    ]
    for r in data["progress_rows"]:
        lines.append(f"| **{r[0]}** | **{r[1]}** | {r[2]} | {r[3]} | **{r[4]}** | **{r[5]}** | {r[6]} |")

    lines += [
        "",
        "### 1.2. Bảng Kiểm toán Dữ liệu và Hiệu năng Lưu trữ (Storage & Data Scale Audit)",
        "",
        "| Tầng dữ liệu | Bảng chính | Định dạng | Số bản ghi | Số cột | Size Parquet | Size CSV thô | Tỷ lệ tiết kiệm |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in data["storage_rows"]:
        lines.append(f"| **{r[0]}** | {r[1]} | {r[2]} | **{r[3]}** | {r[4]} | **{r[5]}** | {r[6]} | **{r[7]}** |")

    lines += [
        "",
        "### 1.3. Bảng Nghiệm thu Hiệu năng Mô hình Học máy (Machine Learning Benchmarks)",
        "",
        "| Mô hình AI | Thuật toán áp dụng | Tập dữ liệu kiểm thử | Chỉ số đánh giá chính | Độ trễ phản hồi (trong container) | Trạng thái |",
        "| :--- | :--- | :--- | :--- | :---: | :---: |",
    ]
    for r in data["ml_rows"]:
        lines.append(f"| **{r[0]}** | {r[1]} | {r[2]} | {r[3]} | **{r[4]}** | **{r[5]}** |")

    lines += [
        "",
        f"#### Chi tiết Chỉ số Phân loại Cảm xúc — Biến thể B (Tập test sạch {fmt_int(ct['samples'])} mẫu):",
        f"- **Lớp Positive ({fmt_int(cm['false_negative'] + cm['true_positive'])} mẫu):** Precision: {fmt_pct(ct['positive_class']['precision'], True)} | Recall: {fmt_pct(ct['positive_class']['recall'], True)} | F1-Score: {fmt_pct(ct['positive_class']['f1_score'], True)}",
        f"- **Lớp Negative ({fmt_int(cm['true_negative'] + cm['false_positive'])} mẫu):** Precision: {fmt_pct(ct['negative_class']['precision'], True)} | Recall: {fmt_pct(ct['negative_class']['recall'], True)} | F1-Score: {fmt_pct(ct['negative_class']['f1_score'], True)}",
        f"- **Chỉ số tổng hợp (Clean Test):** Accuracy: **{fmt_pct(ct['accuracy'], True)}** | Balanced Accuracy: **{fmt_pct(ct['balanced_accuracy'], True)}** | Macro F1: **{fmt_pct(ct['macro_f1'], True)}** | Weighted F1: **{fmt_pct(ct['weighted_f1'], True)}** | ROC-AUC: **{fmt_dec(ct['roc_auc'], 4)}**",
        f"- **Tập test đầy đủ ({fmt_int(ft['samples'])} mẫu, phụ):** Accuracy: {fmt_pct(ft['accuracy'], True)} | Balanced Accuracy: {fmt_pct(ft['balanced_accuracy'], True)} | Macro F1: {fmt_pct(ft['macro_f1'], True)} | ROC-AUC: {fmt_dec(ft['roc_auc'], 4)}",
        f"- **Kiểm định chéo 5 fold × 3 lần lặp (tập sạch):** Accuracy `{fmt_dec(cv_b['accuracy']['mean'], 4)} ± {fmt_dec(cv_b['accuracy']['std'], 4)}` | Balanced Accuracy `{fmt_dec(cv_b['balanced_accuracy']['mean'], 4)} ± {fmt_dec(cv_b['balanced_accuracy']['std'], 4)}` | Macro F1 `{fmt_dec(cv_b['macro_f1']['mean'], 4)} ± {fmt_dec(cv_b['macro_f1']['std'], 4)}` | ROC-AUC `{fmt_dec(cv_b['roc_auc']['mean'], 4)} ± {fmt_dec(cv_b['roc_auc']['std'], 4)}`",
        f"- **Phương pháp đo độ trễ Serving**: 100 lần gọi sau 5 warmup bên trong container Docker (`localhost:5000`, Gunicorn `1w × 4t`). Recommender tính toán **{fmt_dec(ic['recommend_internal_median_ms'], 1)} ms** (p95 {fmt_dec(ic['recommend_internal_p95_ms'], 1)} ms), `/api/recommend` HTTP **{fmt_dec(ic['recommend_http_median_ms'], 1)} ms** (p95 {fmt_dec(ic['recommend_http_p95_ms'], 1)} ms), `/api/search` **{fmt_dec(ic['search_http_median_ms'], 1)} ms** (p95 {fmt_dec(ic['search_http_p95_ms'], 1)} ms), `/api/sentiment` **{fmt_dec(ic['sentiment_http_median_ms'], 1)} ms** (p95 {fmt_dec(ic['sentiment_http_p95_ms'], 1)} ms). *(Ghi chú: đo từ máy chủ Windows qua WSL2 có p95 {fmt_dec(wh['sentiment_http_p95_ms'], 1)}–{fmt_dec(wh['search_http_p95_ms'], 1)} ms do chi phí chuyển cổng.)*",
        "",
        "### 1.4. Bảng Tổng hợp Sự cố Kỹ thuật & Giải pháp Đã Xử lý (Troubleshooting Matrix)",
        "",
        "| Sự cố kỹ thuật | Triệu chứng & Tác động | Nguyên nhân gốc rễ (Root Cause) | Giải pháp kỹ thuật đã áp dụng |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for r in data["troubleshooting_rows"]:
        lines.append(f"| **{r[0]}** | {r[1]} | {r[2]} | {r[3]} |")

    lines += [
        "",
        "### 1.5. Trạng thái Triển khai & Hướng Phát triển Tiếp theo",
        "1. **Đóng gói Container Docker (`Dockerfile`, `docker-compose.yml`) — ĐÃ HOÀN THÀNH:** Đóng gói `python:3.14-slim` + Gunicorn + non-root user (`uid 1000`) + Web UI tĩnh tại `/` + bộ điều phối tối thiểu `run_pipeline.py`.",
        "2. **Tích hợp Điều phối Toàn trình (Dagster / Airflow) — Hướng phát triển:** Mở rộng từ `run_pipeline.py` sang DAG có lịch chạy định kỳ và cảnh báo tự động.",
        "3. **Power BI Service Gateway & PySpark/Iceberg Cluster — Hướng phát triển:** Thiết lập Scheduled Refresh lên Power BI Service và tích hợp `spark_session.py` khi dữ liệu vượt quy mô máy đơn.",
        "",
        "---",
        "",
        "## CHƯƠNG V: PHÂN TÍCH TOÁN HỌC VÀ CƠ CHẾ ÁP DỤNG CÁC MÔ HÌNH PHÂN TÍCH",
        "",
        "### 5.1. Mô hình Gợi ý Phim theo Nội dung (Content-Based Filtering — Công thức V2)",
        "$$\\text{Soup}(m) = (\\text{Overview} \\times 2) \\cup (\\text{Genres} \\times 2) \\cup (\\text{Keywords} \\times 3) \\cup (\\text{Director} \\times 2) \\cup \\text{Top\\_Cast} \\cup \\text{Writers\\_Producers} \\quad (1)$$",
        "$$\\text{FinalScore}(m_i) = 0,90 \\cdot \\text{CosineSim}(\\mathbf{v}_q, \\mathbf{v}_i) + 0,08 \\cdot \\text{NormRating}(m_i) + 0,02 \\cdot \\text{NormPop}(m_i) \\quad (5)$$",
        f"Ma trận thưa CSR `{fmt_int(rec['catalog_size'])} × {fmt_int(rec['vocab_size'])}` (`{fmt_int(rec['nnz'])}` phần tử khác 0) tiêu tốn **{fmt_dec(rec['csr_total_mib'])} MiB** (`data` {fmt_dec(rec['csr_data_mib'])} MiB + `indices` {fmt_dec(rec['csr_indices_mib'])} MiB + `indptr` {fmt_dec(rec['csr_indptr_mib'], 3)} MiB), tiết kiệm **{fmt_pct(rec['csr_vs_dense_nv_savings_pct'])}** so với ma trận dày {fmt_dec(rec['dense_nv_gib'])} GiB (cộng thêm `_tfidf_T` lúc phục vụ tổng ~**{fmt_dec(rec['serving_both_csr_mib'])} MiB**).",
        "",
        "### 5.2. Mô hình Phân tích Cảm xúc Khán giả (Sentiment Classifier — Biến thể B)",
        f"Giữ lại 11 từ phủ định trong TF-IDF (`10.000` đặc trưng) và cân bằng trọng số lớp trên tập huấn luyện sạch ({fmt_int(sent['train_samples_clean'])} mẫu: {fmt_int(sent['train_pos'])} dương / {fmt_int(sent['train_neg'])} âm):",
        "$$W_c = \\frac{N_{\\text{total}}}{2 \\times N_c} \\quad (8)$$",
        f"$$\\implies W_{{\\text{{neg}}}} = \\frac{{{fmt_int(sent['train_samples_clean'])}}}{{2 \\times {fmt_int(sent['train_neg'])}}} \\approx {fmt_dec(sent['w_neg'], 3)}, \\quad W_{{\\text{{pos}}}} = \\frac{{{fmt_int(sent['train_samples_clean'])}}}{{2 \\times {fmt_int(sent['train_pos'])}}} \\approx {fmt_dec(sent['w_pos'], 3)}$$",
        "$$\\mathcal{L}(\\mathbf{w}, b) = -\\frac{1}{N} \\sum_{i=1}^{N} \\left[ W_1 y_i \\ln(\\sigma(z_i)) + W_0 (1 - y_i) \\ln(1 - \\sigma(z_i)) \\right] + \\frac{1}{2 C N} \\|\\mathbf{w}\\|_2^2 \\quad (9)$$",
        "",
        "### 5.3. Bảng Đối chiếu Công thức Toán học — Triển khai Mã nguồn — Trích dẫn Tham khảo",
        "",
        "| Ký hiệu | Tên công thức | Biểu thức tóm tắt | File & Hàm triển khai | Trích dẫn |",
        "| :---: | :--- | :--- | :--- | :---: |",
    ]
    for r in data["formula_table"]:
        lines.append(f"| **{r[0]}** | {r[1]} | {r[2]} | `{r[3]}` | {r[4]} |")

    lines += [
        "",
        "---",
        "",
        "## CHƯƠNG VI: PHÂN TÍCH HẠN CHẾ KỸ THUẬT VÀ ĐỊNH HƯỚNG PHÁT TRIỂN",
        "",
    ]
    for idx, (title, desc) in enumerate(data["limitations"], 1):
        lines.append(f"### 6.{idx}. {title}")
        lines.append(desc)
        lines.append("")

    lines += [
        "---",
        "",
        "## CHƯƠNG VII: DANH MỤC TÀI LIỆU THAM KHẢO KHOA HỌC (REFERENCES)",
        "",
    ]
    for ref_id, ref_txt in data["references"]:
        lines.append(f"- **{ref_id}** {ref_txt}")

    with open(OUT_MD, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"Generated Markdown report: {OUT_MD}")


def write_docx(data: dict) -> None:
    f = data["facts"]
    rec, sent = f["recommender"], f["sentiment"]
    ct = sent["clean_test"]
    ic = f["serving_latency"]["in_container_http"]

    doc = docx.Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.75)
        sec.bottom_margin = Inches(0.75)
        sec.left_margin = Inches(0.75)
        sec.right_margin = Inches(0.75)

    def add_h1(txt):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(6)
        _set_font(p.add_run(txt), size=14, bold=True, color_rgb=(27, 54, 93))

    def add_h2(txt):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(4)
        _set_font(p.add_run(txt), size=11.5, bold=True, color_rgb=(37, 99, 235))

    def add_p(txt, bold_prefix=""):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(5)
        if bold_prefix:
            _set_font(p.add_run(bold_prefix), size=10.5, bold=True)
        _set_font(p.add_run(txt), size=10.5)

    def add_table(headers, rows, widths):
        tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
        for ci, h in enumerate(headers):
            tbl.rows[0].cells[ci].text = h
        for ri, row in enumerate(rows, 1):
            for ci, val in enumerate(row):
                tbl.rows[ri].cells[ci].text = str(val)
                for p in tbl.rows[ri].cells[ci].paragraphs:
                    for run in p.runs:
                        _set_font(run, size=9.0, bold=(ci == 0))
        _format_table(tbl, col_widths=widths)
        doc.add_paragraph()

    # Cover Header
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_font(p_title.add_run("BÁO CÁO TIẾN ĐỘ & NGHIỆM THU KỸ THUẬT\nDATA LAKEHOUSE & AI RECOMMENDATION PLATFORM"), size=16, bold=True, color_rgb=(27, 54, 93))

    add_p(f"Tác giả: {f['project']['author']} (MSSV: {f['project']['student_id']}) | Ngày cập nhật: {data['report_date']} | Đồng bộ tự động từ docs/facts.json.")

    # KPI Summary
    add_h1("CHƯƠNG I: BÁO CÁO TIẾN ĐỘ VÀ NGHIỆM THU KỸ THUẬT")
    add_h2("1.1. Bảng Tiến độ Toàn trình")
    add_table(
        ["STT", "Hạng mục", "Tầng", "Trọng số", "Trạng thái", "%", "Nghiệm thu kỹ thuật"],
        data["progress_rows"],
        [0.4, 1.55, 0.95, 0.6, 0.85, 0.45, 2.2],
    )

    add_h2("1.2. Kiểm toán Lưu trữ (Bronze / Silver / Gold)")
    add_table(
        ["Tầng", "Bảng chính", "Định dạng", "Bản ghi", "Cột", "Parquet", "CSV", "Tiết kiệm"],
        data["storage_rows"],
        [0.85, 1.7, 0.75, 0.65, 0.6, 0.7, 0.7, 1.05],
    )

    add_h2("1.3. Hiệu năng Mô hình Học máy & Độ trễ Serving")
    add_table(
        ["Mô hình AI", "Thuật toán", "Tập dữ liệu", "Chỉ số chính", "Độ trễ (container)", "Trạng thái"],
        data["ml_rows"],
        [1.15, 1.25, 1.15, 1.75, 1.05, 0.65],
    )

    add_h2("1.4. Bảng Tổng hợp Sự cố & Giải pháp")
    add_table(
        ["Sự cố", "Triệu chứng", "Nguyên nhân gốc", "Giải pháp"],
        data["troubleshooting_rows"],
        [1.2, 1.5, 1.6, 2.7],
    )

    add_h1("CHƯƠNG V: CƠ SỞ TOÁN HỌC VÀ ĐỐI CHIẾU MÃ NGUỒN")
    add_p(
        f"Metadata Soup V2 (2×Overview, 2×Genres, 3×Keywords, 2×Director, 1×Cast, 1×Writers), tái xếp hạng 0,90×Sim + 0,08×NormRating + 0,02×NormPop. "
        f"Ma trận CSR {fmt_int(rec['catalog_size'])}×{fmt_int(rec['vocab_size'])} tốn {fmt_dec(rec['csr_total_mib'])} MiB (phục vụ ~{fmt_dec(rec['serving_both_csr_mib'])} MiB gồm _tfidf_T), "
        f"tiết kiệm {fmt_pct(rec['csr_vs_dense_nv_savings_pct'])} so với ma trận dày {fmt_dec(rec['dense_nv_gib'])} GiB. "
        f"Sentiment Biến thể B giữ 11 từ phủ định, W_neg = {fmt_dec(sent['w_neg'], 3)}, W_pos = {fmt_dec(sent['w_pos'], 3)}, "
        f"điều chuẩn L2 hệ số 1/(2CN), đạt Macro F1 {fmt_pct(ct['macro_f1'], True)} và ROC-AUC {fmt_dec(ct['roc_auc'], 4)} trên tập test sạch."
    )
    add_table(
        ["Ký hiệu", "Công thức", "Biểu thức tóm tắt", "File & Hàm", "Trích dẫn"],
        data["formula_table"],
        [0.65, 1.25, 2.1, 1.85, 1.15],
    )

    add_h1("CHƯƠNG VI: HẠN CHẾ KỸ THUẬT VÀ HƯỚNG PHÁT TRIỂN")
    for idx, (title, desc) in enumerate(data["limitations"], 1):
        add_p(desc, bold_prefix=f"6.{idx}. {title}: ")

    add_h1("CHƯƠNG VII: TÀI LIỆU THAM KHẢO")
    for ref_id, ref_txt in data["references"]:
        add_p(ref_txt, bold_prefix=f"{ref_id} ")

    doc.save(OUT_DOCX)
    print(f"Generated DOCX report: {OUT_DOCX}")


def build_full_report():
    facts = load_facts()
    data = build_report_data(facts)
    write_markdown(data)
    write_docx(data)


if __name__ == "__main__":
    build_full_report()
