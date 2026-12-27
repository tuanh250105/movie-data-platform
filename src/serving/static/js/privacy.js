/* ==========================================================================
   Privacy page controller — theme toggle + confirmed DELETE /api/user/me
   ========================================================================== */

(function () {
  "use strict";

  const THEME_KEY = "movie_ui_theme";
  const COOKIE_SEEN_KEY = "movie_ui_cookie_seen";
  const CACHE_KEY = "movie_ui_cache_v1";

  function applyTheme(theme) {
    if (theme === "light" || theme === "dark") {
      document.documentElement.setAttribute("data-theme", theme);
      try { localStorage.setItem(THEME_KEY, theme); } catch (_) {}
    }
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      const isLight = getEffectiveTheme() === "light";
      btn.textContent = isLight ? "Giao diện tối" : "Giao diện sáng";
      btn.setAttribute("aria-pressed", String(isLight));
    }
  }

  function getEffectiveTheme() {
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light" || attr === "dark") return attr;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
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

  function initDeleteFlow() {
    const openBtn = document.getElementById("open-delete-modal");
    const backdrop = document.getElementById("confirm-backdrop");
    const modal = document.getElementById("confirm-modal");
    const cancelBtn = document.getElementById("cancel-delete-btn");
    const closeBtn = document.getElementById("close-delete-modal");
    const confirmBtn = document.getElementById("confirm-delete-btn");
    const statusBox = document.getElementById("delete-status");

    if (!openBtn || !modal) return;

    function setBgInert(on) {
      ["site-header", "main-content", "site-footer"].forEach((id) => {
        const n = document.getElementById(id);
        if (!n) return;
        if (on) { n.setAttribute("inert", ""); n.setAttribute("aria-hidden", "true"); }
        else { n.removeAttribute("inert"); n.removeAttribute("aria-hidden"); }
      });
    }

    function openModal() {
      backdrop.classList.remove("hidden");
      modal.classList.remove("hidden");
      setBgInert(true);
      cancelBtn.focus();
    }

    function closeModal() {
      backdrop.classList.add("hidden");
      modal.classList.add("hidden");
      setBgInert(false);
      openBtn.focus();
    }

    openBtn.addEventListener("click", openModal);
    cancelBtn.addEventListener("click", closeModal);
    closeBtn.addEventListener("click", closeModal);
    backdrop.addEventListener("click", closeModal);
    document.addEventListener("keydown", (e) => {
      if (modal.classList.contains("hidden")) return;
      if (e.key === "Escape") { closeModal(); return; }
      if (e.key === "Tab") {
        const btns = [closeBtn, cancelBtn, confirmBtn].filter((b) => b && !b.disabled);
        if (!btns.length) return;
        if (e.shiftKey && document.activeElement === btns[0]) { e.preventDefault(); btns[btns.length - 1].focus(); }
        else if (!e.shiftKey && document.activeElement === btns[btns.length - 1]) { e.preventDefault(); btns[0].focus(); }
      }
    });

    confirmBtn.addEventListener("click", async () => {
      confirmBtn.disabled = true;
      try {
        await window.APP_API.deleteUserMe();
        try {
          sessionStorage.removeItem(CACHE_KEY);
          localStorage.removeItem(COOKIE_SEEN_KEY);
        } catch (_) {}
        closeModal();
        statusBox.className = "status-banner status-success";
        statusBox.textContent = "Đã xóa toàn bộ dữ liệu tương tác ẩn danh và hủy cookie ml_uid của bạn.";
        statusBox.classList.remove("hidden");
      } catch (err) {
        closeModal();
        const formatted = window.APP_API.formatApiError(err);
        statusBox.className = "status-banner status-error";
        statusBox.textContent = formatted.text;
        statusBox.classList.remove("hidden");
      } finally {
        confirmBtn.disabled = false;
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initDeleteFlow();
  });
})();
