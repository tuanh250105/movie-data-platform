/* ==========================================================================
   i18n dictionary — Vietnamese primary, structured for future English support
   NOTE: No hardcoded catalog counts or ML accuracy numbers; all metrics come
   dynamically from GET /api/health.
   ========================================================================== */

window.APP_I18N = {
  lang: "vi",
  vi: {
    brand: "Kho Phim Lakehouse",
    themeToLight: "Giao diện sáng",
    themeToDark: "Giao diện tối",
    loading: "Đang tải dữ liệu...",
    retry: "Thử lại",
    reloadPage: "Tải lại trang",
    close: "Đóng",
    understood: "Đã hiểu",
    techDetails: "Chi tiết kỹ thuật",

    // Tabs
    tabExplore: "Khám phá",
    tabPersonal: "Dành cho bạn",
    tabWatchlist: "Xem sau",
    tabSentiment: "Cảm xúc",

    // Explore
    exploreTitle: "Khám phá kho phim",
    exploreSub: "Tìm kiếm tác phẩm theo tựa đề, mở chi tiết để xem phim tương tự theo nội dung.",
    searchPlaceholder: "Nhập tên phim (vd: Batman, Inception, Furie...)",
    searchBtn: "Tìm kiếm",
    quickChipsLabel: "Gợi ý thử:",
    exploreEmpty: "Nhập tên phim vào ô tìm kiếm hoặc chọn một gợi ý nhanh bên trên để bắt đầu.",
    searchCount: (n, q) => `Tìm thấy ${n} kết quả cho "${q}".`,
    sourceFastPath: "Đã tìm thấy phim mới trực tiếp từ TMDb. Phim này chưa tham gia mô hình gợi ý cho đến lần làm mới dữ liệu kế tiếp.",
    sourceCacheMiss: (q) => `Không tìm thấy phim khớp với "${q}" trong kho hiện tại.`,
    sourceMaintenanceLocked: "Hệ thống đang chạy cập nhật dữ liệu định kỳ. Tìm kiếm phim mới tạm hoãn ít phút; bạn vẫn có thể duyệt danh mục hiện có.",
    searchQueryTooLong: "Từ khóa tìm kiếm tối đa 100 ký tự.",

    // Detail drawer
    detailTitle: "Chi tiết tác phẩm",
    directorLabel: "Đạo diễn",
    genresLabel: "Thể loại",
    yearLabel: "Năm phát hành",
    ratingLabel: "Điểm TMDb",
    unknownValue: "Chưa rõ",
    votesUnit: "lượt",
    likeBtn: "Thích",
    likeActiveBtn: "✓ Đã thích",
    dislikeBtn: "Không thích",
    dislikeActiveBtn: "✓ Không thích",
    watchlistAddBtn: "Xem sau",
    watchlistSavedBtn: "✓ Đã lưu Xem sau",
    notRecommendableBanner: "Chưa có trong mô hình - sẽ có sau lần làm mới kế tiếp.",
    recLockedBtn: "Gợi ý tạm khóa",
    similarTitle: "Phim tương tự (Top-10)",
    sortLabel: "Sắp xếp:",
    sortFinal: "Ưu tiên nội dung + điểm",
    sortSimilarity: "Chỉ theo độ tương đồng",
    similarNote: "Gợi ý dựa trên độ tương đồng nội dung (thang 0-1), không phải dự đoán xác suất bạn sẽ xem. Thứ tự xếp hạng kết hợp độ tương đồng, điểm đánh giá và độ phổ biến nên cột tương đồng có thể không giảm dần tuyệt đối.",
    simScoreLabel: "Độ tương đồng nội dung (0-1):",
    reasonSameDirector: (d) => `Cùng đạo diễn: ${d}`,
    reasonSameGenres: (g) => `Cùng thể loại: ${g}`,
    noSimilarFound: "Chưa có danh sách phim tương tự cho tác phẩm này.",

    // Genre Vietnamese mapping (fixed table)
    genreMap: {
      "action": "Hành động",
      "adventure": "Phiêu lưu",
      "animation": "Hoạt hình",
      "comedy": "Hài",
      "crime": "Hình sự",
      "documentary": "Tài liệu",
      "drama": "Chính kịch",
      "family": "Gia đình",
      "fantasy": "Giả tưởng",
      "history": "Lịch sử",
      "horror": "Kinh dị",
      "music": "Âm nhạc",
      "mystery": "Bí ẩn",
      "romance": "Lãng mạn",
      "science fiction": "Khoa học viễn tưởng",
      "tv movie": "Phim truyền hình",
      "thriller": "Giật gân",
      "war": "Chiến tranh",
      "western": "Viễn Tây",
      "action & adventure": "Hành động & Phiêu lưu",
      "sci-fi & fantasy": "Khoa học viễn tưởng & Giả tưởng",
      "war & politics": "Chiến tranh & Chính trị",
      "kids": "Thiếu nhi",
      "soap": "Tâm lý dài tập",
      "talk": "Trò chuyện",
      "reality": "Thực tế",
      "news": "Tin tức",
    },

    // Personal tab
    personalTitle: "Dành cho bạn",
    personalSub: "Gợi ý cá nhân hóa dựa trên các phim bạn đã bấm Thích hoặc Không thích. Không cần đăng nhập.",
    strategyLabels: {
      hybrid_user_profile: "Gợi ý theo sở thích của bạn",
      cold_start_fallback: "Gợi ý khởi động (phổ biến và được đánh giá cao)",
      empty_catalog: "Danh mục hiện trống",
    },
    coldStartMessage: "Bạn chưa thích phim nào. Hãy thích vài phim ở mục Khám phá để hệ thống cá nhân hóa danh sách cho bạn. Dưới đây là các phim đánh giá cao mặc định (có cân bằng theo số lượt bình chọn).",
    goToExplore: "Sang mục Khám phá",

    // Watchlist tab
    watchlistTitle: "Danh sách Xem sau",
    watchlistSub: (n) => `Bạn đang lưu ${n} phim (tối đa 200 phim).`,
    watchlistEmpty: "Danh sách Xem sau đang trống. Mở bất kỳ bộ phim nào và bấm \"Xem sau\" để lưu lại.",
    watchlistRemoveBtn: "Bỏ lưu",
    watchlistFallbackTitle: (id) => `Phim #${id}`,

    // Sentiment tab
    sentimentTitle: "Phân tích cảm xúc đánh giá",
    sentimentSub: "Nhập đoạn nhận xét phim bằng tiếng Anh để phân loại Tích cực hoặc Tiêu cực.",
    sentimentPlaceholder: "Nhập đánh giá phim bằng tiếng Anh (khuyến nghị từ 10 từ trở lên)...",
    sentimentBtn: "Phân tích cảm xúc",
    sentimentCounter: (words, chars) => `${words} từ | ${chars} / 5.000 ký tự`,
    sentimentEmptyErr: "Vui lòng nhập nội dung đánh giá trước khi phân tích.",
    sentimentTooLongErr: "Văn bản vượt quá giới hạn 5.000 ký tự.",
    sentimentPos: "Tích cực (Positive)",
    sentimentNeg: "Tiêu cực (Negative)",
    sentimentConfidence: {
      high: "Độ tin cậy: Cao",
      medium: "Độ tin cậy: Trung bình",
      low: "Độ tin cậy: Thấp",
    },
    probPosLabel: "Tích cực",
    probNegLabel: "Tiêu cực",
    shortTextWarn: "Văn bản dưới 10 từ thường thiếu ngữ cảnh; kết quả phân loại có thể kém ổn định.",
    lowConfidenceWarn: "Xác suất hai lớp khá gần nhau (độ tin cậy thấp). Nên xem kết quả ở mức tham khảo.",
    sentimentLimitNote: "Giới hạn mô hình: Bộ phân loại tuyến tính còn hạn chế với câu nói mỉa mai ẩn dụ và câu phủ định ngắn. Xem chi tiết số liệu đánh giá tại \"Về hệ thống & hạn chế\".",

    // Cookie notice
    cookieNotice: "Hệ thống dùng cookie thiết yếu ml_uid để lưu danh sách Thích và Xem sau ẩn danh (tự xóa sau 365 ngày không hoạt động; không lưu tên hay email).",
    privacyLinkText: "Xem chính sách quyền riêng tư",

    // Footer & Health
    tmdbAttribution: "This product uses the TMDB API but is not endorsed or certified by TMDB.",
    healthUnavailable: "Trạng thái hệ thống: không thể kiểm tra lúc này.",
    healthSummary: (appVer, modVer, count, ageText) => `Ứng dụng: ${appVer} | Mô hình: ${modVer} | Danh mục: ${count} tác phẩm | Dữ liệu: ${ageText}`,
    ageNeverRun: "chưa chạy làm mới tự động",
    ageMinutes: (m) => `${m} phút trước`,
    ageHours: (h) => `${h} giờ trước`,
    ageDays: (d) => `${d} ngày trước`,
    aboutBtn: "Về hệ thống & hạn chế",
    aboutTitle: "Về hệ thống & hạn chế đã kiểm chứng",

    // Errors
    errNotInModel: "Chưa có trong mô hình - sẽ có sau lần làm mới kế tiếp.",
    errMovieNotFound: "Không tìm thấy bộ phim này trong danh mục.",
    errQuotaExceeded: "Danh sách của bạn đã đạt giới hạn 200 phim. Hãy bỏ bớt phim cũ trước khi thêm mới.",
    errRateLimit: (sec) => `Bạn thao tác quá nhanh. Vui lòng thử lại sau ${sec} giây.`,
    errNewUserLimit: (sec) => `Mạng của bạn vừa tạo quá nhiều phiên mới. Vui lòng thử lại sau ${sec} giây.`,
    errCsrf: "Phiên gửi yêu cầu không hợp lệ. Vui lòng tải lại trang và thử lại.",
    errPayloadTooLarge: "Dữ liệu gửi lên vượt quá giới hạn cho phép (64 KB). Vui lòng rút ngắn nội dung.",
    errServer: "Máy chủ đang gặp sự cố tạm thời. Vui lòng thử lại sau ít phút.",
    errNetwork: "Không thể kết nối tới máy chủ. Vui lòng kiểm tra mạng rồi thử lại.",
    errGeneric: "Không thể hoàn tất yêu cầu. Vui lòng thử lại.",
    posterAlt: (title) => `Áp phích phim ${title}`,
    posterMissing: "Chưa có áp phích",
  },
  en: {},
};

window.t = function t(key, ...args) {
  const dict = window.APP_I18N[window.APP_I18N.lang] || window.APP_I18N.vi;
  const val = dict[key];
  if (typeof val === "function") return val(...args);
  return val !== undefined ? val : key;
};
