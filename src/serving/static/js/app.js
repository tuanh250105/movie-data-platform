/* ==========================================================================
   Main Application Controller — Pure JS, Strict CSP & Safe DOM API (Phase B2)
   ========================================================================== */

(function () {
  "use strict";

  const THEME_KEY = "movie_ui_theme";
  const COOKIE_SEEN_KEY = "movie_ui_cookie_seen";
  const CACHE_KEY = "movie_ui_cache_v1";
  const TMDB_IMG_BASE = "https://image.tmdb.org/t/p/w342";
  const POSTER_PATH_RE = /^\/[A-Za-z0-9._-]+$/;
  const HASH_MOVIE_RE = /^phim\/([1-9]\d*)$/;
  const DEBOUNCE_MS = 350;
  const CHIPS = ["Batman", "Inception", "Furie", "Parasite", "Interstellar"];
  const TABS = ["kham-pha", "danh-cho-ban", "xem-sau", "cam-xuc"];

  const state = {
    activeTab: "kham-pha",
    userLoaded: false,
    likes: new Set(),
    dislikes: new Set(),
    watchlist: [],
    movieCache: new Map(),
    healthData: null,
    searchAbort: null,
    searchTimer: null,
    lastQuery: "",
    activeChip: "",
    personalAbort: null,
    detailAbort: null,
    currentDetailMovie: null,
    currentSortBy: "final",
    lastFocusedBeforeOverlay: null,
    activeOverlayEl: null,
    countdownTimers: [],
  };

  /* -------------------- Utilities -------------------- */
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function fmtDecimal(val, digits) {
    if (typeof val !== "number" || Number.isNaN(val)) return "-";
    return val.toFixed(digits !== undefined ? digits : 2).replace(".", ",");
  }

  function fmtInt(val) {
    if (typeof val !== "number" || Number.isNaN(val)) return "";
    return val.toLocaleString("vi-VN");
  }

  function titleCaseName(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    return s
      .split(/\s+/)
      .map((w) => (w.length ? w.charAt(0).toUpperCase() + w.slice(1) : ""))
      .join(" ");
  }

  function localizeGenres(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    const map = window.APP_I18N.vi.genreMap || {};
    return s
      .split(",")
      .map((g) => {
        const clean = g.trim();
        if (!clean) return "";
        const mapped = map[clean.toLowerCase()];
        return mapped || titleCaseName(clean);
      })
      .filter(Boolean)
      .join(", ");
  }

  function getTitleInitials(title) {
    const words = String(title || "M").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return "M";
    if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
    return (words[0][0] + words[1][0]).toUpperCase();
  }

  function loadSessionCache() {
    try {
      const raw = sessionStorage.getItem(CACHE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        Object.keys(parsed).forEach((k) => {
          const id = parseInt(k, 10);
          if (id > 0 && parsed[k]) state.movieCache.set(id, parsed[k]);
        });
      }
    } catch (_) {}
  }

  function saveMovieToCache(movie) {
    if (!movie || !movie.movieId) return;
    const id = Number(movie.movieId);
    const prev = state.movieCache.get(id) || {};
    state.movieCache.set(id, Object.assign({}, prev, movie));
    try {
      const entries = Array.from(state.movieCache.entries()).slice(-150);
      const obj = {};
      entries.forEach(([k, v]) => { obj[String(k)] = v; });
      sessionStorage.setItem(CACHE_KEY, JSON.stringify(obj));
    } catch (_) {}
  }

  function clearCountdowns() {
    state.countdownTimers.forEach((id) => clearInterval(id));
    state.countdownTimers = [];
  }

  /* -------------------- Background Inert & Focus Trap -------------------- */
  function setBackgroundInert(isInert) {
    ["site-header", "main-content", "cookie-banner", "site-footer"].forEach((id) => {
      const node = document.getElementById(id);
      if (!node) return;
      if (isInert) {
        node.setAttribute("inert", "");
        node.setAttribute("aria-hidden", "true");
      } else {
        node.removeAttribute("inert");
        node.removeAttribute("aria-hidden");
      }
    });
  }

  function getFocusableElements(container) {
    if (!container) return [];
    const sel = 'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';
    return Array.from(container.querySelectorAll(sel)).filter((n) => !n.classList.contains("hidden") && n.offsetParent !== null);
  }

  function handleFocusTrap(e) {
    if (e.key !== "Tab" || !state.activeOverlayEl) return;
    const focusables = getFocusableElements(state.activeOverlayEl);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  /* -------------------- Theme -------------------- */
  function getEffectiveTheme() {
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light" || attr === "dark") return attr;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }

  function applyTheme(theme) {
    if (theme === "light" || theme === "dark") {
      document.documentElement.setAttribute("data-theme", theme);
      try { localStorage.setItem(THEME_KEY, theme); } catch (_) {}
    }
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      const isLight = getEffectiveTheme() === "light";
      btn.textContent = isLight ? window.t("themeToDark") : window.t("themeToLight");
      btn.setAttribute("aria-pressed", String(isLight));
    }
  }

  function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem(THEME_KEY); } catch (_) {}
    applyTheme(saved || getEffectiveTheme());
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      btn.addEventListener("click", () => {
        applyTheme(getEffectiveTheme() === "light" ? "dark" : "light");
      });
    }
  }

  /* -------------------- Cookie Notice (first write, in-flow, never covers footer/drawer) -------------------- */
  function isCookieNoticeSeen() {
    try { return localStorage.getItem(COOKIE_SEEN_KEY) === "1"; } catch (_) { return false; }
  }

  function showCookieNoticeIfNeeded() {
    if (isCookieNoticeSeen()) return;
    const mainBanner = document.getElementById("cookie-banner");
    const drawerNote = document.getElementById("drawer-cookie-note");
    if (mainBanner) mainBanner.classList.remove("hidden");
    if (drawerNote && state.currentDetailMovie) drawerNote.classList.remove("hidden");
  }

  function dismissCookieNotice() {
    const mainBanner = document.getElementById("cookie-banner");
    const drawerNote = document.getElementById("drawer-cookie-note");
    if (mainBanner) mainBanner.classList.add("hidden");
    if (drawerNote) drawerNote.classList.add("hidden");
    try { localStorage.setItem(COOKIE_SEEN_KEY, "1"); } catch (_) {}
  }

  /* -------------------- Reusable UI Builders -------------------- */
  function buildPosterElement(movie, small) {
    const frame = el("div", small ? "rec-thumb" : "poster-frame");
    const title = (movie && movie.title) ? String(movie.title) : window.t("unknownValue");
    const posterPath = movie && movie.poster_path ? String(movie.poster_path).trim() : "";

    function showFallback() {
      clearNode(frame);
      const fb = el("div", "poster-fallback");
      fb.appendChild(el("span", "poster-initials", getTitleInitials(title)));
      if (!small) fb.appendChild(el("span", "poster-fallback-title", title));
      frame.appendChild(fb);
    }

    if (POSTER_PATH_RE.test(posterPath)) {
      const img = document.createElement("img");
      img.className = "poster-img";
      img.src = TMDB_IMG_BASE + posterPath;
      img.alt = window.t("posterAlt", title);
      img.referrerPolicy = "no-referrer";
      img.loading = "lazy";
      img.width = small ? 52 : 300;
      img.height = small ? 78 : 450;
      img.addEventListener("error", showFallback, { once: true });
      frame.appendChild(img);
    } else {
      showFallback();
    }
    return frame;
  }

  function renderSkeletonGrid(container, count) {
    clearNode(container);
    container.setAttribute("aria-busy", "true");
    const n = count || 8;
    for (let i = 0; i < n; i++) {
      const card = el("div", "skeleton-card");
      card.setAttribute("aria-hidden", "true");
      card.appendChild(el("div", "skeleton-poster"));
      card.appendChild(el("div", "skeleton-line"));
      card.appendChild(el("div", "skeleton-line skeleton-line-short"));
      container.appendChild(card);
    }
  }

  function renderStatusBanner(container, opts) {
    clearNode(container);
    if (!opts || !opts.text) {
      container.classList.add("hidden");
      return;
    }
    container.className = "status-banner" + (opts.variant ? " status-" + opts.variant : "");
    container.classList.remove("hidden");

    const p = el("p", "", opts.text);
    container.appendChild(p);

    if (opts.rawNotice) {
      const details = el("details", "tech-details");
      details.appendChild(el("summary", "", window.t("techDetails")));
      details.appendChild(el("p", "", opts.rawNotice));
      container.appendChild(details);
    }

    if (opts.retryFn || opts.needsReload) {
      const actions = el("div", "status-actions");
      if (opts.needsReload) {
        const reloadBtn = el("button", "btn btn-sm", window.t("reloadPage"));
        reloadBtn.type = "button";
        reloadBtn.addEventListener("click", () => window.location.reload());
        actions.appendChild(reloadBtn);
      } else if (opts.retryFn) {
        const retryBtn = el("button", "btn btn-sm", window.t("retry"));
        retryBtn.type = "button";
        if (opts.countdown && opts.countdown > 0) {
          let rem = opts.countdown;
          retryBtn.disabled = true;
          const timerId = setInterval(() => {
            rem -= 1;
            if (rem <= 0) {
              clearInterval(timerId);
              retryBtn.disabled = false;
              p.textContent = opts.countdownDoneText || window.t("retry");
            } else {
              p.textContent = opts.countdownFormatter ? opts.countdownFormatter(rem) : window.t("errRateLimit", rem);
            }
          }, 1000);
          state.countdownTimers.push(timerId);
        }
        retryBtn.addEventListener("click", () => opts.retryFn());
        actions.appendChild(retryBtn);
      }
      container.appendChild(actions);
    }
  }

  function showApiError(container, err, retryFn) {
    clearCountdowns();
    const info = window.APP_API.formatApiError(err);
    renderStatusBanner(container, {
      variant: "error",
      text: info.text,
      retryFn: info.retryable ? retryFn : null,
      needsReload: info.needsReload,
      countdown: info.countdown,
      countdownFormatter: err.errorCode === "NEW_USER_RATE_LIMIT_EXCEEDED"
        ? (s) => window.t("errNewUserLimit", s)
        : (s) => window.t("errRateLimit", s),
      countdownDoneText: "Đã hết thời gian chờ. Bạn có thể bấm Thử lại.",
    });
  }

  function buildMovieCard(movie, extraOptions) {
    saveMovieToCache(movie);
    const opts = extraOptions || {};
    const card = el("article", "movie-card");

    const trigger = el("button", "card-trigger");
    trigger.type = "button";
    trigger.appendChild(buildPosterElement(movie, false));

    const body = el("div", "card-body");
    body.appendChild(el("h2", "card-title", movie.title || window.t("watchlistFallbackTitle", movie.movieId)));

    const meta = el("div", "card-meta");
    if (movie.release_year) meta.appendChild(el("span", "", String(movie.release_year)));
    if (typeof movie.vote_average === "number" && movie.vote_average > 0) {
      const votes = (typeof movie.vote_count === "number" && movie.vote_count > 0)
        ? ` (${fmtInt(movie.vote_count)})`
        : "";
      meta.appendChild(el("span", "", `★ ${fmtDecimal(movie.vote_average, 1)}${votes}`));
    }
    if (movie.media_type === "tv") {
      meta.appendChild(el("span", "badge badge-tv", "Phim bộ"));
    } else if (movie.media_type === "movie") {
      meta.appendChild(el("span", "badge badge-movie", "Phim"));
    }
    if (movie.recommendable === false) {
      meta.appendChild(el("span", "badge", "Mới từ TMDb"));
    }
    body.appendChild(meta);
    if (movie.because_you_liked && movie.because_you_liked.title) {
      body.appendChild(el("p", "card-reason", `Vì bạn thích: ${movie.because_you_liked.title}`));
    }
    trigger.appendChild(body);
    trigger.addEventListener("click", () => openMovieDetail(movie));
    card.appendChild(trigger);

    if (opts.showRemoveWatchlist) {
      const footer = el("div", "card-footer");
      const rmBtn = el("button", "btn btn-sm btn-danger", window.t("watchlistRemoveBtn"));
      rmBtn.type = "button";
      rmBtn.addEventListener("click", () => handleWatchlistToggle(movie.movieId, "remove"));
      footer.appendChild(rmBtn);
      card.appendChild(footer);
    }

    return card;
  }

  /* -------------------- User State (Lazy Loaded) -------------------- */
  async function ensureUserStateLoaded() {
    if (state.userLoaded) return;
    const data = await window.APP_API.getUserState();
    applyUserState(data);
    state.userLoaded = true;
  }

  function applyUserState(data) {
    if (!data) return;
    state.likes = new Set((data.likes || []).map(Number));
    state.dislikes = new Set((data.dislikes || []).map(Number));
    state.watchlist = (data.watchlist || []).map(Number);
    updateDetailActionButtons();
  }

  async function handleFeedback(movieId, action) {
    showCookieNoticeIfNeeded();
    const prevLikes = new Set(state.likes);
    const prevDislikes = new Set(state.dislikes);

    const nextAction =
      (action === "like" && state.likes.has(movieId)) ||
      (action === "dislike" && state.dislikes.has(movieId))
        ? "remove"
        : action;

    state.likes.delete(movieId);
    state.dislikes.delete(movieId);
    if (nextAction === "like") state.likes.add(movieId);
    if (nextAction === "dislike") state.dislikes.add(movieId);
    updateDetailActionButtons();

    const detailStatus = document.getElementById("detail-status");
    try {
      const data = await window.APP_API.postFeedback(movieId, nextAction);
      applyUserState(data);
      state.userLoaded = true;
      if (detailStatus) detailStatus.classList.add("hidden");
    } catch (err) {
      state.likes = prevLikes;
      state.dislikes = prevDislikes;
      updateDetailActionButtons();
      if (detailStatus) showApiError(detailStatus, err, () => handleFeedback(movieId, action));
    }
  }

  async function handleWatchlistToggle(movieId, forcedAction) {
    showCookieNoticeIfNeeded();
    const prevList = state.watchlist.slice();
    const exists = state.watchlist.includes(movieId);
    const nextAction = forcedAction || (exists ? "remove" : "add");

    if (nextAction === "add" && !exists) state.watchlist.unshift(movieId);
    if (nextAction === "remove") state.watchlist = state.watchlist.filter((id) => id !== movieId);
    updateDetailActionButtons();
    if (state.activeTab === "xem-sau") renderWatchlistFromState();

    const errTarget = state.currentDetailMovie
      ? document.getElementById("detail-status")
      : document.getElementById("watchlist-status");
    try {
      const data = await window.APP_API.postWatchlist(movieId, nextAction);
      applyUserState(data);
      state.userLoaded = true;
      if (state.activeTab === "xem-sau") renderWatchlistFromState();
      if (errTarget) errTarget.classList.add("hidden");
    } catch (err) {
      state.watchlist = prevList;
      updateDetailActionButtons();
      if (state.activeTab === "xem-sau") renderWatchlistFromState();
      if (errTarget) showApiError(errTarget, err, () => handleWatchlistToggle(movieId, forcedAction));
    }
  }

  /* -------------------- Tab 1: Explore / Search -------------------- */
  function updateActiveChipUi(query) {
    const qLower = (query || "").trim().toLowerCase();
    state.activeChip = CHIPS.find((c) => c.toLowerCase() === qLower) || "";
    document.querySelectorAll("#quick-chips .chip").forEach((btn) => {
      const isActive = btn.dataset.chip === state.activeChip;
      btn.classList.toggle("chip-active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));
    });
  }

  async function runSearch(query) {
    const q = (query || "").trim();
    updateActiveChipUi(q);
    const statusBox = document.getElementById("explore-status");
    const grid = document.getElementById("explore-grid");
    const emptyBox = document.getElementById("explore-empty");

    if (!q) {
      clearNode(grid);
      statusBox.classList.add("hidden");
      emptyBox.classList.remove("hidden");
      return;
    }

    if (q.length > 100) {
      renderStatusBanner(statusBox, { variant: "warn", text: window.t("searchQueryTooLong") });
      return;
    }

    state.lastQuery = q;
    emptyBox.classList.add("hidden");
    statusBox.classList.add("hidden");

    if (state.searchAbort) state.searchAbort.abort();
    state.searchAbort = new AbortController();

    renderSkeletonGrid(grid, 8);
    const mtSelect = document.getElementById("filter-media-type");
    const genreSelect = document.getElementById("filter-genre");
    const filters = {
      mediaType: mtSelect ? mtSelect.value : "",
      genre: genreSelect ? genreSelect.value : "",
    };
    try {
      const data = await window.APP_API.searchMovies(q, 20, state.searchAbort.signal, filters);
      clearNode(grid);
      grid.setAttribute("aria-busy", "false");

      const results = data.results || [];
      const src = data.source || "local_catalog";

      if (src === "maintenance_locked") {
        renderStatusBanner(statusBox, {
          variant: "warn",
          text: window.t("sourceMaintenanceLocked"),
          rawNotice: data.notice || "",
          retryFn: () => runSearch(q),
        });
      } else if (src === "on_demand_fast_path") {
        renderStatusBanner(statusBox, {
          variant: "warn",
          text: window.t("sourceFastPath"),
          rawNotice: data.notice || "",
        });
      } else if (src === "cache_miss" || results.length === 0) {
        renderStatusBanner(statusBox, {
          variant: "warn",
          text: window.t("sourceCacheMiss", q),
          rawNotice: data.notice || "",
        });
      } else {
        renderStatusBanner(statusBox, {
          variant: "success",
          text: window.t("searchCount", results.length, q),
        });
      }

      results.forEach((m) => grid.appendChild(buildMovieCard(m)));
    } catch (err) {
      if (err && err.name === "AbortError") return;
      clearNode(grid);
      grid.setAttribute("aria-busy", "false");
      showApiError(statusBox, err, () => runSearch(q));
    }
  }

  /* -------------------- Detail Drawer -------------------- */
  function computeOverlapReason(target, rec) {
    if (!target || !rec) return "";
    const tDir = (target.director || "").trim();
    const rDir = (rec.director || "").trim();
    if (tDir && rDir && tDir.toLowerCase() === rDir.toLowerCase()) {
      return window.t("reasonSameDirector", titleCaseName(rDir));
    }
    const tGenres = (target.genres || "").split(",").map((s) => s.trim()).filter(Boolean);
    const rGenres = (rec.genres || "").split(",").map((s) => s.trim()).filter(Boolean);
    if (tGenres.length && rGenres.length) {
      const tSet = new Set(tGenres.map((g) => g.toLowerCase()));
      const common = rGenres.filter((g) => tSet.has(g.toLowerCase())).slice(0, 3);
      if (common.length) return window.t("reasonSameGenres", localizeGenres(common.join(", ")));
    }
    return "";
  }

  function updateDetailActionButtons() {
    const m = state.currentDetailMovie;
    if (!m) return;
    const id = Number(m.movieId);
    const likeBtn = document.getElementById("detail-like-btn");
    const dislikeBtn = document.getElementById("detail-dislike-btn");
    const wlBtn = document.getElementById("detail-watchlist-btn");
    if (!likeBtn || !dislikeBtn || !wlBtn) return;

    const liked = state.likes.has(id);
    const disliked = state.dislikes.has(id);
    const saved = state.watchlist.includes(id);

    likeBtn.classList.toggle("btn-active", liked);
    likeBtn.setAttribute("aria-pressed", String(liked));
    likeBtn.textContent = liked ? window.t("likeActiveBtn") : window.t("likeBtn");

    dislikeBtn.classList.toggle("btn-active", disliked);
    dislikeBtn.setAttribute("aria-pressed", String(disliked));
    dislikeBtn.textContent = disliked ? window.t("dislikeActiveBtn") : window.t("dislikeBtn");

    wlBtn.classList.toggle("btn-active", saved);
    wlBtn.setAttribute("aria-pressed", String(saved));
    wlBtn.textContent = saved ? window.t("watchlistSavedBtn") : window.t("watchlistAddBtn");
  }

  function renderDetailHero(movie) {
    const hero = document.getElementById("detail-hero");
    clearNode(hero);
    hero.appendChild(buildPosterElement(movie, false));

    const info = el("div");
    info.appendChild(el("h3", "panel-title", movie.title || window.t("watchlistFallbackTitle", movie.movieId)));

    const ul = el("ul", "detail-meta-list");
    if (movie.release_year) ul.appendChild(el("li", "", `${window.t("yearLabel")}: ${movie.release_year}`));
    if (movie.director) ul.appendChild(el("li", "", `${window.t("directorLabel")}: ${titleCaseName(movie.director)}`));
    if (movie.genres) ul.appendChild(el("li", "", `${window.t("genresLabel")}: ${localizeGenres(movie.genres)}`));
    if (typeof movie.vote_average === "number" && movie.vote_average > 0) {
      const votes = movie.vote_count ? ` (${fmtInt(movie.vote_count)} ${window.t("votesUnit")})` : "";
      ul.appendChild(el("li", "", `${window.t("ratingLabel")}: ${fmtDecimal(movie.vote_average, 1)} / 10${votes}`));
    }
    info.appendChild(ul);

    const actions = el("div", "detail-actions");
    const likeBtn = el("button", "btn btn-sm", window.t("likeBtn"));
    likeBtn.id = "detail-like-btn";
    likeBtn.type = "button";
    likeBtn.addEventListener("click", () => handleFeedback(Number(movie.movieId), "like"));

    const dislikeBtn = el("button", "btn btn-sm", window.t("dislikeBtn"));
    dislikeBtn.id = "detail-dislike-btn";
    dislikeBtn.type = "button";
    dislikeBtn.addEventListener("click", () => handleFeedback(Number(movie.movieId), "dislike"));

    const wlBtn = el("button", "btn btn-sm", window.t("watchlistAddBtn"));
    wlBtn.id = "detail-watchlist-btn";
    wlBtn.type = "button";
    wlBtn.addEventListener("click", () => handleWatchlistToggle(Number(movie.movieId)));

    actions.appendChild(likeBtn);
    actions.appendChild(dislikeBtn);
    actions.appendChild(wlBtn);
    info.appendChild(actions);

    hero.appendChild(info);
    updateDetailActionButtons();
  }

  async function loadRecommendationsForDetail(movie) {
    const recBox = document.getElementById("detail-recs");
    const detailStatus = document.getElementById("detail-status");
    const sortSelect = document.getElementById("detail-sort-select");

    if (movie.recommendable === false) {
      clearNode(recBox);
      if (sortSelect) sortSelect.disabled = true;
      renderStatusBanner(detailStatus, {
        variant: "warn",
        text: window.t("notRecommendableBanner"),
      });
      const lockedBtn = el("button", "btn btn-sm", window.t("recLockedBtn"));
      lockedBtn.type = "button";
      lockedBtn.disabled = true;
      recBox.appendChild(lockedBtn);
      return;
    }

    if (sortSelect) sortSelect.disabled = false;
    detailStatus.classList.add("hidden");
    clearNode(recBox);
    for (let i = 0; i < 4; i++) {
      const sk = el("div", "skeleton-line");
      sk.setAttribute("aria-hidden", "true");
      recBox.appendChild(sk);
    }

    if (state.detailAbort) state.detailAbort.abort();
    state.detailAbort = new AbortController();

    try {
      const data = await window.APP_API.getRecommend(
        movie.movieId,
        10,
        state.currentSortBy,
        state.detailAbort.signal
      );
      if (data.target_movie) {
        state.currentDetailMovie = data.target_movie;
        saveMovieToCache(data.target_movie);
        renderDetailHero(data.target_movie);
      }
      clearNode(recBox);
      const recs = data.recommendations || [];
      if (!recs.length) {
        recBox.appendChild(el("p", "panel-subtitle", window.t("noSimilarFound")));
        return;
      }
      recs.forEach((rec) => {
        saveMovieToCache(rec);
        const item = el("button", "rec-item");
        item.type = "button";
        item.appendChild(buildPosterElement(rec, true));

        const content = el("div");
        const titleLine = el("strong", "", `#${rec.rank} ${rec.title}${rec.release_year ? ` (${rec.release_year})` : ""}`);
        content.appendChild(titleLine);

        const simVal = typeof rec.similarity_score === "number" ? fmtDecimal(rec.similarity_score, 2) : "-";
        content.appendChild(el("div", "rec-scores", `${window.t("simScoreLabel")} ${simVal}`));

        const reason = computeOverlapReason(state.currentDetailMovie, rec);
        if (reason) content.appendChild(el("div", "rec-reason", reason));

        item.appendChild(content);
        item.addEventListener("click", () => openMovieDetail(rec));
        recBox.appendChild(item);
      });
    } catch (err) {
      if (err && err.name === "AbortError") return;
      clearNode(recBox);
      if (err.errorCode === "NOT_IN_MODEL_YET" && sortSelect) sortSelect.disabled = true;
      showApiError(detailStatus, err, () => loadRecommendationsForDetail(movie));
    }
  }

  function openMovieDetail(movie) {
    if (!state.activeOverlayEl) state.lastFocusedBeforeOverlay = document.activeElement;
    state.currentDetailMovie = movie;
    const backdrop = document.getElementById("drawer-backdrop");
    const drawer = document.getElementById("detail-drawer");
    backdrop.classList.remove("hidden");
    drawer.classList.remove("hidden");
    state.activeOverlayEl = drawer;
    setBackgroundInert(true);

    renderDetailHero(movie);
    loadRecommendationsForDetail(movie);
    if (window.location.hash !== `#phim/${movie.movieId}`) {
      history.replaceState(null, "", `#phim/${movie.movieId}`);
    }
    const closeBtn = document.getElementById("close-drawer-btn");
    if (closeBtn) closeBtn.focus();
  }

  function closeMovieDetail() {
    document.getElementById("drawer-backdrop").classList.add("hidden");
    document.getElementById("detail-drawer").classList.add("hidden");
    const drawerNote = document.getElementById("drawer-cookie-note");
    if (drawerNote) drawerNote.classList.add("hidden");
    state.currentDetailMovie = null;
    state.activeOverlayEl = null;
    setBackgroundInert(false);
    if (window.location.hash.startsWith("#phim/")) {
      history.replaceState(null, "", `#${state.activeTab}`);
    }
    if (state.lastFocusedBeforeOverlay && typeof state.lastFocusedBeforeOverlay.focus === "function") {
      state.lastFocusedBeforeOverlay.focus();
    }
  }

  /* -------------------- Tab 2: Personal -------------------- */
  async function loadPersonalTab() {
    const statusBox = document.getElementById("personal-status");
    const grid = document.getElementById("personal-grid");
    const strategyBadge = document.getElementById("personal-strategy-badge");

    if (state.personalAbort) state.personalAbort.abort();
    state.personalAbort = new AbortController();

    renderSkeletonGrid(grid, 8);
    statusBox.classList.add("hidden");

    try {
      const data = await window.APP_API.getPersonal(10, state.personalAbort.signal);
      clearNode(grid);
      grid.setAttribute("aria-busy", "false");

      const stratKey = data.strategy || "cold_start_fallback";
      const stratMap = window.APP_I18N.vi.strategyLabels;
      if (strategyBadge) {
        strategyBadge.textContent = stratMap[stratKey] || stratMap.cold_start_fallback;
      }

      if ((data.liked_count || 0) === 0) {
        renderStatusBanner(statusBox, {
          variant: "warn",
          text: window.t("coldStartMessage"),
        });
      }

      (data.recommendations || []).forEach((m) => grid.appendChild(buildMovieCard(m)));
    } catch (err) {
      if (err && err.name === "AbortError") return;
      clearNode(grid);
      grid.setAttribute("aria-busy", "false");
      showApiError(statusBox, err, () => loadPersonalTab());
    }
  }

  /* -------------------- Tab 3: Watchlist -------------------- */
  async function loadWatchlistTab() {
    const statusBox = document.getElementById("watchlist-status");
    const grid = document.getElementById("watchlist-grid");
    const emptyBox = document.getElementById("watchlist-empty");

    statusBox.classList.add("hidden");
    emptyBox.classList.add("hidden");
    renderSkeletonGrid(grid, 4);

    try {
      await ensureUserStateLoaded();
      const missingIds = state.watchlist.filter((id) => !state.movieCache.has(id));
      for (let i = 0; i < missingIds.length; i += 50) {
        const chunk = missingIds.slice(i, i + 50);
        const batch = await window.APP_API.getMoviesByIds(chunk);
        (batch.results || []).forEach((m) => saveMovieToCache(m));
      }
      renderWatchlistFromState();
    } catch (err) {
      clearNode(grid);
      grid.setAttribute("aria-busy", "false");
      showApiError(statusBox, err, () => loadWatchlistTab());
    }
  }

  function renderWatchlistFromState() {
    const grid = document.getElementById("watchlist-grid");
    const emptyBox = document.getElementById("watchlist-empty");
    const sub = document.getElementById("watchlist-sub");
    clearNode(grid);
    grid.setAttribute("aria-busy", "false");
    if (sub) sub.textContent = window.t("watchlistSub", state.watchlist.length);

    if (!state.watchlist.length) {
      emptyBox.classList.remove("hidden");
      return;
    }
    emptyBox.classList.add("hidden");
    state.watchlist.forEach((id) => {
      const movie = state.movieCache.get(id) || { movieId: id, title: window.t("watchlistFallbackTitle", id) };
      grid.appendChild(buildMovieCard(movie, { showRemoveWatchlist: true }));
    });
  }

  /* -------------------- Tab 4: Sentiment -------------------- */
  function updateSentimentCounter() {
    const ta = document.getElementById("sentiment-input");
    const counter = document.getElementById("sentiment-counter");
    if (!ta || !counter) return;
    const text = ta.value;
    const trimmed = text.trim();
    const words = trimmed ? trimmed.split(/\s+/).length : 0;
    counter.textContent = window.t("sentimentCounter", words, text.length);
  }

  async function runSentiment() {
    const ta = document.getElementById("sentiment-input");
    const statusBox = document.getElementById("sentiment-status");
    const resultBox = document.getElementById("sentiment-result");
    const submitBtn = document.getElementById("sentiment-submit");
    const text = (ta.value || "").trim();

    statusBox.classList.add("hidden");
    if (!text) {
      renderStatusBanner(statusBox, { variant: "warn", text: window.t("sentimentEmptyErr") });
      return;
    }
    if (text.length > 5000) {
      renderStatusBanner(statusBox, { variant: "warn", text: window.t("sentimentTooLongErr") });
      return;
    }

    submitBtn.disabled = true;
    clearNode(resultBox);
    resultBox.classList.remove("hidden");
    resultBox.setAttribute("aria-busy", "true");
    resultBox.appendChild(el("div", "skeleton-line"));
    resultBox.appendChild(el("div", "skeleton-line skeleton-line-short"));

    try {
      const data = await window.APP_API.postSentiment(text);
      clearNode(resultBox);
      resultBox.setAttribute("aria-busy", "false");

      const isPos = data.predicted_sentiment === "positive";
      const headline = el("div", "sentiment-headline");
      headline.appendChild(el("span", isPos ? "label-positive" : "label-negative", isPos ? window.t("sentimentPos") : window.t("sentimentNeg")));

      const confMap = window.APP_I18N.vi.sentimentConfidence;
      headline.appendChild(el("span", "badge", confMap[data.confidence] || confMap.medium));
      resultBox.appendChild(headline);

      const pPos = (data.probabilities && typeof data.probabilities.positive === "number") ? data.probabilities.positive : 0;
      const pNeg = (data.probabilities && typeof data.probabilities.negative === "number") ? data.probabilities.negative : 0;

      const buildMeterRow = (labelText, value, cls) => {
        const row = el("div", "prob-row");
        row.appendChild(el("span", "", labelText));
        const meter = document.createElement("meter");
        meter.className = "prob-meter " + cls;
        meter.min = 0;
        meter.max = 1;
        meter.value = value;
        meter.textContent = fmtDecimal(value, 2);
        row.appendChild(meter);
        row.appendChild(el("span", "", fmtDecimal(value, 2)));
        return row;
      };

      resultBox.appendChild(buildMeterRow(window.t("probPosLabel"), pPos, "prob-meter-pos"));
      resultBox.appendChild(buildMeterRow(window.t("probNegLabel"), pNeg, "prob-meter-neg"));

      if (data.short_text_warning) {
        const w = el("div", "status-banner status-warn");
        w.appendChild(el("p", "", window.t("shortTextWarn")));
        const det = el("details", "tech-details");
        det.appendChild(el("summary", "", window.t("techDetails")));
        det.appendChild(el("p", "", data.short_text_warning));
        w.appendChild(det);
        resultBox.appendChild(w);
      }

      if (data.warning) {
        const w = el("div", "status-banner status-warn");
        w.appendChild(el("p", "", window.t("lowConfidenceWarn")));
        const det = el("details", "tech-details");
        det.appendChild(el("summary", "", window.t("techDetails")));
        det.appendChild(el("p", "", data.warning));
        w.appendChild(det);
        resultBox.appendChild(w);
      }
    } catch (err) {
      clearNode(resultBox);
      resultBox.classList.add("hidden");
      resultBox.setAttribute("aria-busy", "false");
      showApiError(statusBox, err, () => runSentiment());
    } finally {
      submitBtn.disabled = false;
    }
  }

  /* -------------------- Health & About Modal (Dynamic Metrics) -------------------- */
  function formatDataAge(data) {
    if (!data || data.last_refresh_status === "NEVER_RUN" || data.data_age_seconds === null || data.data_age_seconds === undefined) {
      return window.t("ageNeverRun");
    }
    const sec = Number(data.data_age_seconds);
    if (sec < 3600) return window.t("ageMinutes", Math.max(1, Math.round(sec / 60)));
    if (sec < 86400) return window.t("ageHours", Math.round(sec / 3600));
    return window.t("ageDays", Math.round(sec / 86400));
  }

  async function loadHealth() {
    const statusEl = document.getElementById("footer-health");
    try {
      const data = await window.APP_API.getHealth();
      state.healthData = data;
      const appVer = data.app_version || "-";
      const modVer = data.model_version || "-";
      const count = (data.models && data.models.recommender && data.models.recommender.catalog_size)
        ? Number(data.models.recommender.catalog_size).toLocaleString("vi-VN")
        : "-";
      const ageText = formatDataAge(data);
      if (statusEl) statusEl.textContent = window.t("healthSummary", appVer, modVer, count, ageText);
      populateAboutModal(data);
    } catch (_) {
      if (statusEl) statusEl.textContent = window.t("healthUnavailable");
    }
  }

  function populateAboutModal(data) {
    const body = document.getElementById("about-modal-body");
    if (!body) return;
    clearNode(body);

    const rec = data && data.models ? data.models.recommender : null;
    const sent = data && data.models ? data.models.sentiment_classifier : null;
    const metrics = sent && sent.clean_test_metrics ? sent.clean_test_metrics : null;

    body.appendChild(el("p", "", "Hệ thống vận hành hai mô hình học máy gọn nhẹ trên CPU từ kho dữ liệu Medallion Lakehouse (Parquet + DuckDB/Delta Lake):"));

    const ul = el("ul");
    if (rec) {
      ul.appendChild(el("li", "", `Gợi ý phim (${fmtInt(rec.catalog_size)} tác phẩm, ${fmtInt(rec.features_dimension)} đặc trưng TF-IDF CSR): Phim tương tự dùng chiến lược ${rec.default_sort_strategy}; Dành cho bạn dùng chiến lược ${rec.personal_hybrid_strategy}. Gợi ý theo nội dung không phải dự đoán xác suất xem.`));
      ul.appendChild(el("li", "", "Phạm vi đánh giá ngoại tuyến (MovieLens ml-latest-small, phần giao khoảng 51% danh mục): tác vụ dự đoán \"phim kế tiếp\" khác với \"phim tương tự\". Gợi ý cá nhân hóa đạt độ chính xác tương đương nhóm phim phổ biến nhưng bao phủ nhiều phim hơn trong danh mục."));
    }
    if (sent && metrics) {
      ul.appendChild(el("li", "", `Phân tích cảm xúc (${sent.algorithm}, ${sent.variant}): đo trên tập kiểm thử sạch đạt Accuracy ${fmtDecimal(metrics.accuracy * 100, 2)}%, Balanced Accuracy ${fmtDecimal(metrics.balanced_accuracy * 100, 2)}%, Macro F1 ${fmtDecimal(metrics.macro_f1 * 100, 2)}%, ROC-AUC ${fmtDecimal(metrics.roc_auc, 4)}. Mô hình tuyến tính còn hạn chế trước câu nói mỉa mai và câu phủ định ngắn.`));
    }
    ul.appendChild(el("li", "", "Khởi động nguội (cold_start_fallback): khi chưa có lượt thích nào, danh sách chỉ dựa vào điểm Bayesian TMDb (m=50) kết hợp độ phổ biến (log1p số lượt bình chọn), chưa mang tính cá nhân hóa."));
    ul.appendChild(el("li", "", "Dữ liệu hiển thị: tên đạo diễn lấy từ nguồn TMDb nên có thể không có dấu tiếng Việt; phim mới tìm trực tiếp qua TMDb Fast-Path chưa tham gia mô hình gợi ý cho đến lần làm mới định kỳ kế tiếp."));
    body.appendChild(ul);
  }

  function openAboutModal() {
    state.lastFocusedBeforeOverlay = document.activeElement;
    const modal = document.getElementById("about-modal");
    document.getElementById("modal-backdrop").classList.remove("hidden");
    modal.classList.remove("hidden");
    state.activeOverlayEl = modal;
    setBackgroundInert(true);
    document.getElementById("close-about-btn").focus();
  }

  function closeAboutModal() {
    document.getElementById("modal-backdrop").classList.add("hidden");
    document.getElementById("about-modal").classList.add("hidden");
    state.activeOverlayEl = null;
    setBackgroundInert(false);
    if (state.lastFocusedBeforeOverlay && typeof state.lastFocusedBeforeOverlay.focus === "function") {
      state.lastFocusedBeforeOverlay.focus();
    }
  }

  /* -------------------- Tabs & Hash Routing -------------------- */
  function activateTab(tabId, updateHash) {
    if (!TABS.includes(tabId)) tabId = "kham-pha";
    state.activeTab = tabId;

    TABS.forEach((id) => {
      const btn = document.getElementById(`tab-btn-${id}`);
      const panel = document.getElementById(`panel-${id}`);
      const active = id === tabId;
      if (btn) {
        btn.setAttribute("aria-selected", String(active));
        btn.tabIndex = active ? 0 : -1;
      }
      if (panel) panel.classList.toggle("hidden", !active);
    });

    if (updateHash && window.location.hash !== `#${tabId}`) {
      history.replaceState(null, "", `#${tabId}`);
    }

    if (tabId === "danh-cho-ban") loadPersonalTab();
    if (tabId === "xem-sau") loadWatchlistTab();
  }

  async function handleHashRoute() {
    const hash = (window.location.hash || "").replace(/^#/, "");
    const movieMatch = HASH_MOVIE_RE.exec(hash);
    if (movieMatch) {
      const id = parseInt(movieMatch[1], 10);
      activateTab(state.activeTab, false);
      const cached = state.movieCache.get(id) || { movieId: id, title: window.t("watchlistFallbackTitle", id) };
      openMovieDetail(cached);
      return;
    }
    if (TABS.includes(hash)) {
      activateTab(hash, false);
    } else {
      activateTab("kham-pha", false);
    }
  }

  /* -------------------- Init -------------------- */
  function init() {
    loadSessionCache();
    initTheme();

    const chipRow = document.getElementById("quick-chips");
    if (chipRow) {
      CHIPS.forEach((term) => {
        const chip = el("button", "chip", term);
        chip.type = "button";
        chip.dataset.chip = term;
        chip.setAttribute("aria-pressed", "false");
        chip.addEventListener("click", () => {
          const input = document.getElementById("search-input");
          if (input) input.value = term;
          runSearch(term);
        });
        chipRow.appendChild(chip);
      });
    }

    const tabButtons = TABS.map((id) => document.getElementById(`tab-btn-${id}`)).filter(Boolean);
    tabButtons.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateTab(TABS[idx], true));
      btn.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight") {
          e.preventDefault();
          const next = (idx + 1) % tabButtons.length;
          tabButtons[next].focus();
          activateTab(TABS[next], true);
        } else if (e.key === "ArrowLeft") {
          e.preventDefault();
          const prev = (idx - 1 + tabButtons.length) % tabButtons.length;
          tabButtons[prev].focus();
          activateTab(TABS[prev], true);
        }
      });
    });

    const searchForm = document.getElementById("search-form");
    const searchInput = document.getElementById("search-input");
    if (searchForm && searchInput) {
      searchForm.addEventListener("submit", (e) => {
        e.preventDefault();
        clearTimeout(state.searchTimer);
        runSearch(searchInput.value);
      });
      searchInput.addEventListener("input", () => {
        clearTimeout(state.searchTimer);
        state.searchTimer = setTimeout(() => runSearch(searchInput.value), DEBOUNCE_MS);
      });
      ["filter-media-type", "filter-genre"].forEach((fid) => {
        const sel = document.getElementById(fid);
        if (sel) {
          sel.addEventListener("change", () => {
            if (searchInput.value.trim()) runSearch(searchInput.value);
          });
        }
      });
    }

    document.getElementById("close-drawer-btn").addEventListener("click", closeMovieDetail);
    document.getElementById("drawer-backdrop").addEventListener("click", closeMovieDetail);
    const sortSelect = document.getElementById("detail-sort-select");
    if (sortSelect) {
      sortSelect.addEventListener("change", () => {
        state.currentSortBy = sortSelect.value;
        if (state.currentDetailMovie) loadRecommendationsForDetail(state.currentDetailMovie);
      });
    }

    const sentInput = document.getElementById("sentiment-input");
    if (sentInput) {
      sentInput.addEventListener("input", updateSentimentCounter);
      updateSentimentCounter();
    }
    document.getElementById("sentiment-form").addEventListener("submit", (e) => {
      e.preventDefault();
      runSentiment();
    });

    document.getElementById("open-about-btn").addEventListener("click", openAboutModal);
    document.getElementById("close-about-btn").addEventListener("click", closeAboutModal);
    document.getElementById("modal-backdrop").addEventListener("click", closeAboutModal);
    document.getElementById("dismiss-cookie-btn").addEventListener("click", dismissCookieNotice);
    const drawerDismiss = document.getElementById("drawer-dismiss-cookie");
    if (drawerDismiss) drawerDismiss.addEventListener("click", dismissCookieNotice);
    const wlExploreBtn = document.getElementById("watchlist-go-explore");
    if (wlExploreBtn) wlExploreBtn.addEventListener("click", () => activateTab("kham-pha", true));

    document.addEventListener("keydown", (e) => {
      handleFocusTrap(e);
      if (e.key === "Escape") {
        if (!document.getElementById("about-modal").classList.contains("hidden")) {
          closeAboutModal();
        } else if (!document.getElementById("detail-drawer").classList.contains("hidden")) {
          closeMovieDetail();
        }
      }
    });

    window.addEventListener("hashchange", handleHashRoute);
    handleHashRoute();
    loadHealth();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
