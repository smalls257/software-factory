/* Software Factory Interactive Handbook Reader — Zero External Dependencies */
(function () {
  "use strict";

  const root = document.documentElement;
  const themeBtn = document.getElementById("theme-toggle");
  const themeLabel = document.getElementById("theme-toggle-label");
  const printBtn = document.getElementById("print-guide");
  const searchInput = document.getElementById("guide-search");
  const searchCount = document.getElementById("search-count");
  const searchClear = document.getElementById("search-clear");
  const searchEmpty = document.getElementById("search-empty");
  const searchEmptyQuery = document.getElementById("search-empty-query");

  const lightbox = document.getElementById("lightbox");
  const lightboxImg = document.getElementById("lightbox-img");
  const lightboxBadge = document.getElementById("lightbox-badge");
  const lightboxTitle = document.getElementById("lightbox-title");
  const lightboxCaption = document.getElementById("lightbox-caption");
  const lightboxClose = document.getElementById("lightbox-close");
  const lightboxPrev = document.getElementById("lightbox-prev");
  const lightboxNext = document.getElementById("lightbox-next");
  const lightboxZoom = document.getElementById("lightbox-zoom");
  const lightboxStage = lightbox ? lightbox.querySelector(".lightbox-stage") : null;
  const fontDecBtn = document.getElementById("font-dec");
  const fontResetBtn = document.getElementById("font-reset");
  const fontIncBtn = document.getElementById("font-inc");

  /* ── 0. Live Text Size Scaling (A- / 100% / A+) ────────────────────── */
  let docScale = 1.0;
  try {
    const savedScale = parseFloat(localStorage.getItem("calm-guide-scale") || "1");
    if (!Number.isNaN(savedScale) && savedScale >= 0.85 && savedScale <= 1.4) {
      docScale = savedScale;
    }
  } catch (_) {}

  function applyDocScale(next) {
    docScale = Math.min(1.4, Math.max(0.85, Math.round(next * 20) / 20));
    root.style.setProperty("--doc-scale", String(docScale));
    if (fontResetBtn) {
      fontResetBtn.textContent = Math.round(docScale * 100) + "%";
    }
    try {
      localStorage.setItem("calm-guide-scale", String(docScale));
    } catch (_) {}
  }
  applyDocScale(docScale);

  if (fontDecBtn) fontDecBtn.addEventListener("click", function () { applyDocScale(docScale - 0.1); });
  if (fontResetBtn) fontResetBtn.addEventListener("click", function () { applyDocScale(1.0); });
  if (fontIncBtn) fontIncBtn.addEventListener("click", function () { applyDocScale(docScale + 0.1); });

  /* ── 1. Light / Dark Theme Persistence ─────────────────────────────── */
  function applyTheme(nextTheme) {
    const resolved = nextTheme === "dark" ? "dark" : "light";
    root.setAttribute("data-theme", resolved);
    if (themeLabel) {
      themeLabel.textContent = resolved === "dark" ? "☀ Light" : "☾ Dark";
    }
    try {
      localStorage.setItem("calm-guide-theme", resolved);
    } catch (_) {
      /* file:// private browsing may block localStorage; state remains live in DOM */
    }
  }

  let initialTheme = "light";
  try {
    const stored = localStorage.getItem("calm-guide-theme");
    if (stored === "dark" || stored === "light") {
      initialTheme = stored;
    }
  } catch (_) {}
  applyTheme(initialTheme);

  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      const current = root.getAttribute("data-theme") === "dark" ? "dark" : "light";
      applyTheme(current === "dark" ? "light" : "dark");
    });
  }

  if (printBtn) {
    printBtn.addEventListener("click", function () {
      window.print();
    });
  }

  /* ── 2. Collapsible TOC Groups ─────────────────────────────────────── */
  document.querySelectorAll(".toc-group-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const group = btn.closest(".toc-group");
      if (!group) return;
      const collapsed = group.getAttribute("data-collapsed") === "true";
      group.setAttribute("data-collapsed", collapsed ? "false" : "true");
      btn.setAttribute("aria-expanded", collapsed ? "true" : "false");
    });
  });

  /* ── 3. Active Section Scroll-Spy ──────────────────────────────────── */
  const tocLinks = Array.from(document.querySelectorAll(".toc-link"));
  const linkById = new Map();
  tocLinks.forEach(function (link) {
    const href = link.getAttribute("href") || "";
    if (href.startsWith("#") && href.length > 1) {
      linkById.set(href.slice(1), link);
    }
  });

  function setActiveToc(id) {
    const target = linkById.get(id);
    if (!target) return;
    tocLinks.forEach(function (link) {
      link.classList.toggle("is-active", link === target);
    });
  }

  const trackedTargets = Array.from(
    document.querySelectorAll("section.guide-section[id], article.playbook-card[id]")
  );

  if ("IntersectionObserver" in window && trackedTargets.length > 0) {
    const observer = new IntersectionObserver(
      function (entries) {
        const visible = entries
          .filter(function (e) { return e.isIntersecting; })
          .sort(function (a, b) { return a.boundingClientRect.top - b.boundingClientRect.top; });
        if (visible.length > 0) {
          setActiveToc(visible[0].target.id);
        }
      },
      { rootMargin: "-78px 0px -68% 0px", threshold: [0, 0.15] }
    );
    trackedTargets.forEach(function (el) { observer.observe(el); });
  }

  /* ── 4. Copy-to-Clipboard on CLI Blocks ────────────────────────────── */
  function copyTextFallback(text) {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "readonly");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    document.body.removeChild(area);
  }

  document.querySelectorAll(".copy-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const block = btn.closest(".cli-block");
      const codeEl = block ? block.querySelector("pre code") : null;
      if (!codeEl) return;
      const raw = codeEl.textContent || "";
      const finish = function () {
        btn.textContent = "Copied ✓";
        btn.classList.add("is-copied");
        window.setTimeout(function () {
          btn.textContent = "Copy";
          btn.classList.remove("is-copied");
        }, 1800);
      };
      if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(raw).then(finish).catch(function () {
          copyTextFallback(raw);
          finish();
        });
      } else {
        copyTextFallback(raw);
        finish();
      }
    });
  });

  /* ── 5. Instant Client-Side Search & Highlighting ──────────────────── */
  const searchableBlocks = Array.from(document.querySelectorAll("[data-searchable]"));
  const playbookCards = Array.from(document.querySelectorAll(".playbook-card"));
  const highlightTargets = Array.from(
    document.querySelectorAll(
      ".playbook-card h3, .playbook-summary, .section-header h2, .faq-item h4"
    )
  );
  highlightTargets.forEach(function (el) {
    el.dataset.origText = el.textContent || "";
  });

  function applyHighlight(el, query) {
    const orig = el.dataset.origText || "";
    if (!query) {
      el.textContent = orig;
      return;
    }
    const lower = orig.toLowerCase();
    const qLower = query.toLowerCase();
    const idx = lower.indexOf(qLower);
    if (idx === -1) {
      el.textContent = orig;
      return;
    }
    el.textContent = "";
    el.appendChild(document.createTextNode(orig.slice(0, idx)));
    const mark = document.createElement("mark");
    mark.className = "search-hit";
    mark.textContent = orig.slice(idx, idx + query.length);
    el.appendChild(mark);
    el.appendChild(document.createTextNode(orig.slice(idx + query.length)));
  }

  function runSearch(rawQuery) {
    const query = (rawQuery || "").trim().toLowerCase();
    const tokens = query ? query.split(/\s+/).filter(Boolean) : [];
    let visibleCount = 0;

    searchableBlocks.forEach(function (block) {
      if (block.id === "playbooks") return;
      const hay = (block.textContent || "").toLowerCase();
      const matched = tokens.every(function (t) { return hay.includes(t); });
      block.classList.toggle("is-filtered-out", tokens.length > 0 && !matched);
      if (matched) visibleCount += 1;
      const link = linkById.get(block.id);
      if (link) link.classList.toggle("is-filtered-out", tokens.length > 0 && !matched);
    });

    let matchedPlaybooks = 0;
    playbookCards.forEach(function (card) {
      const hay = ((card.textContent || "") + " " + (card.dataset.keywords || "")).toLowerCase();
      const matched = tokens.every(function (t) { return hay.includes(t); });
      card.classList.toggle("is-filtered-out", tokens.length > 0 && !matched);
      if (matched) {
        matchedPlaybooks += 1;
        visibleCount += 1;
      }
      const link = linkById.get(card.id);
      if (link) link.classList.toggle("is-filtered-out", tokens.length > 0 && !matched);
    });

    const playbooksSection = document.getElementById("playbooks");
    if (playbooksSection) {
      playbooksSection.classList.toggle(
        "is-filtered-out",
        tokens.length > 0 && matchedPlaybooks === 0
      );
    }

    highlightTargets.forEach(function (el) {
      applyHighlight(el, tokens[0] || "");
    });

    if (searchCount) {
      if (tokens.length === 0) {
        searchCount.hidden = true;
      } else {
        searchCount.hidden = false;
        searchCount.textContent = visibleCount + (visibleCount === 1 ? " match" : " matches");
      }
    }
    if (searchClear) {
      searchClear.hidden = tokens.length === 0;
    }
    if (searchEmpty) {
      searchEmpty.classList.toggle("is-visible", tokens.length > 0 && visibleCount === 0);
    }
    if (searchEmptyQuery) {
      searchEmptyQuery.textContent = rawQuery.trim();
    }
  }

  if (searchInput) {
    searchInput.addEventListener("input", function () {
      runSearch(searchInput.value);
    });
  }

  if (searchClear && searchInput) {
    searchClear.addEventListener("click", function () {
      searchInput.value = "";
      runSearch("");
      searchInput.focus();
    });
  }

  /* ── 6. Full-Screen Screenshot Lightbox ─────────────────────── */
  const figures = Array.from(document.querySelectorAll(".shot-figure"));
  let activeFigureIndex = -1;
  let lastTriggerEl = null;
  if (figures.length > 0 && lightboxImg) {
    const firstShot = figures[0].querySelector(".shot-img");
    if (firstShot) lightboxImg.src = firstShot.src;
  }

  function renderLightboxAt(index) {
    if (index < 0 || index >= figures.length) return;
    activeFigureIndex = index;
    const fig = figures[index];
    const img = fig.querySelector(".shot-img");
    const badge = fig.querySelector(".fig-badge");
    const title = fig.querySelector(".shot-title");
    const desc = fig.querySelector(".shot-desc");
    if (!img || !lightboxImg) return;

    lightboxImg.src = img.src;
    lightboxImg.alt = img.alt || "";
    if (lightboxBadge) lightboxBadge.textContent = badge ? badge.textContent : "";
    if (lightboxTitle) lightboxTitle.textContent = title ? title.textContent : "";
    if (lightboxCaption) lightboxCaption.textContent = desc ? desc.textContent : "";
  }

  function setLightboxZoom(zoomed) {
    if (!lightboxStage) return;
    lightboxStage.classList.toggle("is-zoomed", zoomed);
    if (lightboxZoom) {
      lightboxZoom.textContent = zoomed ? "🔍 Fit Screen" : "🔍 Zoom 1.7×";
    }
  }

  if (lightboxZoom) {
    lightboxZoom.addEventListener("click", function () {
      const next = !(lightboxStage && lightboxStage.classList.contains("is-zoomed"));
      setLightboxZoom(next);
    });
  }
  if (lightboxImg) {
    lightboxImg.addEventListener("click", function () {
      const next = !(lightboxStage && lightboxStage.classList.contains("is-zoomed"));
      setLightboxZoom(next);
    });
  }

  function openLightbox(index, triggerEl) {
    if (!lightbox) return;
    lastTriggerEl = triggerEl || null;
    setLightboxZoom(false);
    renderLightboxAt(index);
    lightbox.classList.add("is-open");
    lightbox.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    if (lightboxClose) lightboxClose.focus();
  }

  function closeLightbox() {
    if (!lightbox || !lightbox.classList.contains("is-open")) return;
    lightbox.classList.remove("is-open");
    lightbox.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    if (lastTriggerEl && typeof lastTriggerEl.focus === "function") {
      lastTriggerEl.focus();
    }
  }

  figures.forEach(function (fig, idx) {
    const triggers = fig.querySelectorAll(".shot-img-btn, .zoom-hint-btn");
    triggers.forEach(function (btn) {
      btn.addEventListener("click", function () {
        openLightbox(idx, btn);
      });
    });
  });

  if (lightboxClose) {
    lightboxClose.addEventListener("click", closeLightbox);
  }
  if (lightboxPrev) {
    lightboxPrev.addEventListener("click", function () {
      const prev = (activeFigureIndex - 1 + figures.length) % figures.length;
      renderLightboxAt(prev);
    });
  }
  if (lightboxNext) {
    lightboxNext.addEventListener("click", function () {
      const next = (activeFigureIndex + 1) % figures.length;
      renderLightboxAt(next);
    });
  }
  if (lightbox) {
    lightbox.addEventListener("click", function (ev) {
      if (ev.target === lightbox) {
        closeLightbox();
      }
    });
  }

  /* ── 7. Global Keyboard Shortcuts (/, Esc, ←, →) ───────────────────── */
  document.addEventListener("keydown", function (ev) {
    if (lightbox && lightbox.classList.contains("is-open")) {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeLightbox();
        return;
      }
      if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        renderLightboxAt((activeFigureIndex - 1 + figures.length) % figures.length);
        return;
      }
      if (ev.key === "ArrowRight") {
        ev.preventDefault();
        renderLightboxAt((activeFigureIndex + 1) % figures.length);
        return;
      }
    }

    const activeTag = document.activeElement ? document.activeElement.tagName : "";
    const inField = activeTag === "INPUT" || activeTag === "TEXTAREA" || activeTag === "SELECT";

    if (ev.key === "/" && !inField && !ev.metaKey && !ev.ctrlKey && !ev.altKey) {
      ev.preventDefault();
      if (searchInput) searchInput.focus();
    } else if (ev.key === "Escape" && document.activeElement === searchInput) {
      if (searchInput.value) {
        searchInput.value = "";
        runSearch("");
      } else {
        searchInput.blur();
      }
    }
  });
})();
