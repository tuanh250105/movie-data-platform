/* ==========================================================================
   API Client — Fetch wrapper with AbortController, error_code normalization,
   and Retry-After parsing. Zero external dependencies.
   ========================================================================== */

(function () {
  "use strict";

  class ApiError extends Error {
    constructor(status, errorCode, message, retryAfterSec, rawNotice) {
      super(message || errorCode || "API_ERROR");
      this.name = "ApiError";
      this.status = status;
      this.errorCode = errorCode || "UNKNOWN_ERROR";
      this.retryAfterSec = retryAfterSec || 0;
      this.rawNotice = rawNotice || "";
    }
  }

  async function requestJson(url, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    let res;
    try {
      res = await fetch(url, opts);
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw err;
      }
      throw new ApiError(0, "NETWORK_ERROR", "", 0, "");
    }

    const retryHeader = res.headers.get("Retry-After");
    const retryAfterSec = retryHeader ? Math.max(1, parseInt(retryHeader, 10) || 0) : 0;

    let data = null;
    try {
      data = await res.json();
    } catch (_) {
      data = null;
    }

    if (!res.ok) {
      const code = (data && data.error_code) ? String(data.error_code) : `HTTP_${res.status}`;
      const msg = (data && data.message) ? String(data.message) : "";
      throw new ApiError(res.status, code, msg, retryAfterSec, msg);
    }
    return data || {};
  }

  function formatApiError(err, countdownOverride) {
    const sec = countdownOverride !== undefined ? countdownOverride : (err.retryAfterSec || 60);
    if (err.status === 0 || err.errorCode === "NETWORK_ERROR") {
      return { text: window.t("errNetwork"), retryable: true, needsReload: false, countdown: 0 };
    }
    if (err.errorCode === "NOT_IN_MODEL_YET") {
      return { text: window.t("errNotInModel"), retryable: false, needsReload: false, countdown: 0 };
    }
    if (err.errorCode === "MOVIE_NOT_FOUND") {
      return { text: window.t("errMovieNotFound"), retryable: false, needsReload: false, countdown: 0 };
    }
    if (err.errorCode === "USER_QUOTA_EXCEEDED") {
      return { text: window.t("errQuotaExceeded"), retryable: false, needsReload: false, countdown: 0 };
    }
    if (err.errorCode === "NEW_USER_RATE_LIMIT_EXCEEDED") {
      return { text: window.t("errNewUserLimit", sec), retryable: true, needsReload: false, countdown: sec };
    }
    if (err.status === 429 || err.errorCode === "RATE_LIMIT_EXCEEDED") {
      return { text: window.t("errRateLimit", sec), retryable: true, needsReload: false, countdown: sec };
    }
    if (err.status === 403 || err.errorCode === "CSRF_ORIGIN_MISMATCH") {
      return { text: window.t("errCsrf"), retryable: false, needsReload: true, countdown: 0 };
    }
    if (err.status === 413 || err.errorCode === "PAYLOAD_TOO_LARGE") {
      return { text: window.t("errPayloadTooLarge"), retryable: false, needsReload: false, countdown: 0 };
    }
    if (err.status >= 500) {
      return { text: window.t("errServer"), retryable: true, needsReload: false, countdown: 0 };
    }
    return { text: window.t("errGeneric"), retryable: true, needsReload: false, countdown: 0 };
  }

  window.APP_API = {
    ApiError,
    formatApiError,
    getHealth: () => requestJson("/api/health"),
    searchMovies: (q, limit, signal, filters) => {
      const f = filters || {};
      let url = `/api/search?q=${encodeURIComponent(q)}&limit=${encodeURIComponent(limit || 20)}`;
      if (f.mediaType) url += `&media_type=${encodeURIComponent(f.mediaType)}`;
      if (f.genre) url += `&genre=${encodeURIComponent(f.genre)}`;
      return requestJson(url, { signal });
    },
    getMoviesByIds: (ids) =>
      requestJson(`/api/movies?ids=${encodeURIComponent(ids.join(","))}`),
    getRecommend: (movieId, topK, sortBy, signal) =>
      requestJson(`/api/recommend/${encodeURIComponent(movieId)}?top_k=${encodeURIComponent(topK || 10)}&sort_by=${encodeURIComponent(sortBy || "final")}`, { signal }),
    getPersonal: (topK, signal) =>
      requestJson(`/api/recommend/personal?top_k=${encodeURIComponent(topK || 10)}`, { signal }),
    getUserState: () => requestJson("/api/user/state"),
    postFeedback: (movieId, action) =>
      requestJson("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ movieId, action }),
      }),
    postWatchlist: (movieId, action) =>
      requestJson("/api/watchlist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ movieId, action }),
      }),
    deleteUserMe: () =>
      requestJson("/api/user/me", { method: "DELETE" }),
    postSentiment: (reviewText) =>
      requestJson("/api/sentiment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ review_text: reviewText }),
      }),
  };
})();
