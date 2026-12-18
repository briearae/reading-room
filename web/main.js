(function () {
  document.documentElement.classList.add("js");

  var toggle = document.querySelector(".menu-toggle");
  var nav = document.getElementById("nav-links");
  if (toggle && nav) {
    toggle.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) {
        var first = nav.querySelector("a");
        if (first) first.focus();
      }
    });
    nav.addEventListener("click", function (event) {
      if (event.target.closest("a")) {
        nav.classList.remove("is-open");
        toggle.setAttribute("aria-expanded", "false");
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && nav.classList.contains("is-open")) {
        nav.classList.remove("is-open");
        toggle.setAttribute("aria-expanded", "false");
        toggle.focus();
      }
    });
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("button.play[data-video-id]");
    if (!button) return;
    var id = button.getAttribute("data-video-id");
    if (!id) return;
    var frame = document.createElement("iframe");
    frame.className = "embed";
    frame.src = "https://www.youtube-nocookie.com/embed/" + encodeURIComponent(id) + "?autoplay=1&rel=0";
    frame.title = button.getAttribute("data-title") || "YouTube video";
    frame.setAttribute("allow", "accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share");
    frame.setAttribute("allowfullscreen", "");
    frame.setAttribute("loading", "lazy");
    frame.setAttribute("referrerpolicy", "strict-origin-when-cross-origin");
    button.replaceWith(frame);
  });

  /* ---------- Small storage helpers (never throw) ---------- */
  function readStore(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      if (raw === null) return fallback;
      var value = JSON.parse(raw);
      return value === null || value === undefined ? fallback : value;
    } catch (err) {
      return fallback;
    }
  }

  function writeStore(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (err) {
      return false;
    }
  }

  function pad(n) { return (n < 10 ? "0" : "") + n; }

  function timeLabel(date) {
    return date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  }

  /* ---------- YouTube: three rows, with Hide ---------- */
  (function youtubeRows() {
    var grid = document.querySelector("#youtube .cards.videos");
    if (!grid) return;
    var KEY = "reading-room:hidden-videos:v1";
    var ROWS = parseInt(grid.getAttribute("data-rows"), 10) || 3;
    var status = document.getElementById("yt-status");
    var cards = Array.prototype.slice.call(grid.querySelectorAll(".video-card"));
    var hidden = readStore(KEY, []);
    if (!Array.isArray(hidden)) hidden = [];
    hidden = hidden.filter(function (id) { return typeof id === "string"; });
    var lastHidden = null;
    var undoTimer = null;

    function columns() {
      var tpl = window.getComputedStyle(grid).gridTemplateColumns;
      if (!tpl || tpl === "none") return 1;
      return tpl.split(" ").filter(Boolean).length || 1;
    }

    function save() { writeStore(KEY, hidden); }

    // When a link points at a card below the three rows (e.g. from New This
    // Week), reveal cards up to and including it so the link lands somewhere.
    var revealId = null;

    function layout() {
      var limit = ROWS * columns();
      var available = [];
      cards.forEach(function (card) {
        var id = card.getAttribute("data-video-id");
        if (hidden.indexOf(id) !== -1) {
          card.hidden = true;
        } else {
          available.push(card);
        }
      });
      if (revealId) {
        for (var r = 0; r < available.length; r++) {
          if (available[r].getAttribute("data-video-id") === revealId) {
            limit = Math.max(limit, r + 1);
            break;
          }
        }
      }
      available.forEach(function (card, index) {
        card.hidden = index >= limit;
      });
      renderStatus();
    }

    function revealHashTarget(scroll) {
      var hash = window.location.hash || "";
      if (hash.indexOf("#v-") !== 0) return;
      var id = hash.slice(3);
      try { id = decodeURIComponent(id); } catch (err) { /* keep raw */ }
      var exists = cards.some(function (card) { return card.getAttribute("data-video-id") === id; });
      if (!exists) return;
      revealId = id;
      layout();
      if (scroll) {
        var target = document.getElementById("v-" + id);
        if (target && !target.hidden) target.scrollIntoView();
      }
    }

    function hiddenOnPage() {
      return cards.filter(function (card) {
        return hidden.indexOf(card.getAttribute("data-video-id")) !== -1;
      }).length;
    }

    function link(label, action, aria) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "yt-link";
      b.setAttribute("data-yt-action", action);
      if (aria) b.setAttribute("aria-label", aria);
      b.textContent = label;
      return b;
    }

    function renderStatus() {
      if (!status) return;
      status.textContent = "";
      var n = hiddenOnPage();
      if (!n && !lastHidden) {
        status.hidden = true;
        return;
      }
      status.hidden = false;
      var parts = [];
      if (lastHidden) parts.push("Video hidden");
      if (n && !(lastHidden && n === 1)) parts.push(n + " hidden");
      status.appendChild(document.createTextNode(parts.join(" · ")));
      if (lastHidden) {
        status.appendChild(document.createTextNode(" · "));
        status.appendChild(link("Undo", "undo", "Undo hiding the last video"));
      }
      if (n) {
        status.appendChild(document.createTextNode(" · "));
        status.appendChild(link("Restore all", "restore", "Restore all hidden videos"));
      }
    }

    function clearUndoLater() {
      if (undoTimer) window.clearTimeout(undoTimer);
      undoTimer = window.setTimeout(function () {
        lastHidden = null;
        layout();
      }, 12000);
    }

    function focusAfterHide(card) {
      var visible = cards.filter(function (c) { return !c.hidden; });
      var next = null;
      for (var i = 0; i < visible.length; i++) {
        if (cards.indexOf(visible[i]) > cards.indexOf(card)) { next = visible[i]; break; }
      }
      if (!next && visible.length) next = visible[visible.length - 1];
      var target = next && next.querySelector(".hide-video");
      if (target) target.focus();
      else if (status && !status.hidden) {
        var b = status.querySelector("button");
        if (b) b.focus();
      }
    }

    grid.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-hide-video]");
      if (!btn) return;
      var card = btn.closest(".video-card");
      var id = btn.getAttribute("data-hide-video");
      if (!card || !id) return;
      if (hidden.indexOf(id) === -1) hidden.push(id);
      lastHidden = id;
      revealId = null;
      save();
      layout();
      focusAfterHide(card);
      clearUndoLater();
    });

    if (status) {
      status.addEventListener("click", function (event) {
        var btn = event.target.closest("[data-yt-action]");
        if (!btn) return;
        var action = btn.getAttribute("data-yt-action");
        if (action === "undo" && lastHidden) {
          var id = lastHidden;
          hidden = hidden.filter(function (h) { return h !== id; });
          lastHidden = null;
          if (undoTimer) window.clearTimeout(undoTimer);
          save();
          layout();
          var card = grid.querySelector('.video-card[data-video-id="' + id.replace(/"/g, "") + '"]');
          var target = card && !card.hidden ? card.querySelector(".hide-video") : null;
          if (target) target.focus();
        } else if (action === "restore") {
          hidden = [];
          lastHidden = null;
          revealId = null;
          if (undoTimer) window.clearTimeout(undoTimer);
          save();
          layout();
          var first = grid.querySelector(".video-card:not([hidden]) .hide-video");
          if (first) first.focus();
        }
      });
    }

    var resizeTimer = null;
    window.addEventListener("resize", function () {
      if (resizeTimer) window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(layout, 120);
    });

    window.addEventListener("hashchange", function () { revealHashTarget(true); });
    document.addEventListener("click", function (event) {
      var a = event.target.closest('a[href^="#v-"]');
      if (!a) return;
      var id = a.getAttribute("href").slice(3);
      window.setTimeout(function () {
        revealId = id;
        revealHashTarget(true);
      }, 0);
    });

    layout();
    revealHashTarget(true);
  })();

  /* ---------- Notebook ---------- */
  (function notebook() {
    var app = document.getElementById("notebook-app");
    if (!app) return;
    var KEY = "reading-room:notebook:v1";
    var list = document.getElementById("nb-list");
    var titleEl = document.getElementById("nb-title");
    var dateEl = document.getElementById("nb-date");
    var textEl = document.getElementById("nb-text");
    var statusEl = document.getElementById("nb-status");
    var newBtn = document.getElementById("nb-new");
    var copyBtn = document.getElementById("nb-copy");
    var downloadBtn = document.getElementById("nb-download");
    var deleteBtn = document.getElementById("nb-delete");
    var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

    function todayKey(d) {
      d = d || new Date();
      return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
    }

    function dateLabel(key) {
      var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(key || "");
      if (!m) return key || "";
      return MONTHS[parseInt(m[2], 10) - 1] + " " + parseInt(m[3], 10) + ", " + m[1];
    }

    function newId() {
      return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    }

    function makeEntry() {
      var now = new Date().toISOString();
      return { id: newId(), date: todayKey(), title: dateLabel(todayKey()), body: "", created: now, updated: now };
    }

    function valid(data) {
      return data && Array.isArray(data.entries);
    }

    var data = readStore(KEY, null);
    if (!valid(data)) data = { entries: [], activeId: null };
    data.entries = data.entries.filter(function (e) { return e && typeof e.id === "string"; });
    if (!data.entries.length) {
      var first = makeEntry();
      data.entries.push(first);
      data.activeId = first.id;
    }

    function active() {
      for (var i = 0; i < data.entries.length; i++) {
        if (data.entries[i].id === data.activeId) return data.entries[i];
      }
      data.activeId = data.entries[0].id;
      return data.entries[0];
    }

    function ordered() {
      return data.entries.slice().sort(function (a, b) {
        return String(b.updated || "").localeCompare(String(a.updated || ""));
      });
    }

    function setStatus(text) {
      if (statusEl) statusEl.textContent = text;
    }

    function save(message) {
      var ok = writeStore(KEY, data);
      if (!ok) {
        setStatus("Couldn't save in this browser. Use Download .md to keep a copy.");
        return;
      }
      setStatus(message || ("Saved · " + timeLabel(new Date())));
    }

    function preview(entry) {
      var line = String(entry.body || "").split("\n").map(function (s) { return s.trim(); })
        .filter(Boolean)[0] || "";
      return line.length > 70 ? line.slice(0, 70).replace(/\s+\S*$/, "") + "…" : line;
    }

    function renderList() {
      if (!list) return;
      list.textContent = "";
      ordered().forEach(function (entry) {
        var li = document.createElement("li");
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "nb-item" + (entry.id === data.activeId ? " is-active" : "");
        btn.setAttribute("data-entry-id", entry.id);
        if (entry.id === data.activeId) btn.setAttribute("aria-current", "true");
        var t = document.createElement("span");
        t.className = "nb-item-title";
        t.textContent = entry.title || "Untitled entry";
        var d = document.createElement("span");
        d.className = "nb-item-date";
        var p = preview(entry);
        d.textContent = dateLabel(entry.date) + (p ? " · " + p : " · Blank page");
        btn.appendChild(t);
        btn.appendChild(d);
        li.appendChild(btn);
        list.appendChild(li);
      });
    }

    function renderPage() {
      var entry = active();
      titleEl.value = entry.title || "";
      textEl.value = entry.body || "";
      if (dateEl) {
        var label = dateLabel(entry.date);
        dateEl.textContent = label;
        dateEl.hidden = label === (entry.title || "");
      }
      if (deleteBtn) deleteBtn.textContent = "Delete entry";
      deleteArmed = false;
    }

    function renderAll() {
      renderPage();
      renderList();
    }

    var saveTimer = null;
    function scheduleSave() {
      if (saveTimer) window.clearTimeout(saveTimer);
      setStatus("Saving…");
      saveTimer = window.setTimeout(function () {
        saveTimer = null;
        save();
      }, 350);
    }

    function flush() {
      if (saveTimer) {
        window.clearTimeout(saveTimer);
        saveTimer = null;
        save();
      }
    }

    function touch(entry) {
      entry.updated = new Date().toISOString();
    }

    titleEl.addEventListener("input", function () {
      var entry = active();
      entry.title = titleEl.value;
      if (dateEl) dateEl.hidden = dateLabel(entry.date) === entry.title;
      touch(entry);
      renderList();
      scheduleSave();
    });

    textEl.addEventListener("input", function () {
      var entry = active();
      entry.body = textEl.value;
      touch(entry);
      renderList();
      scheduleSave();
    });

    window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden") flush();
    });

    if (list) {
      list.addEventListener("click", function (event) {
        var btn = event.target.closest("[data-entry-id]");
        if (!btn) return;
        flush();
        data.activeId = btn.getAttribute("data-entry-id");
        save("Saved locally in this browser.");
        renderAll();
        textEl.focus();
      });
    }

    if (newBtn) {
      newBtn.addEventListener("click", function () {
        flush();
        var current = active();
        // Reuse the open page if it is still blank, so empty pages don't pile up.
        if (!String(current.body || "").trim() && (current.title === dateLabel(current.date) || !current.title)) {
          current.date = todayKey();
          current.title = dateLabel(current.date);
          touch(current);
        } else {
          var entry = makeEntry();
          data.entries.push(entry);
          data.activeId = entry.id;
        }
        save("New page · " + dateLabel(todayKey()));
        renderAll();
        textEl.focus();
      });
    }

    function entryMarkdown(entry) {
      var out = "## " + (entry.title || "Untitled entry") + "\n\n";
      var label = dateLabel(entry.date);
      if (label && label !== entry.title) out += "*" + label + "*\n\n";
      out += String(entry.body || "").replace(/\s+$/, "") + "\n";
      return out;
    }

    function allMarkdown() {
      var entries = data.entries.slice().sort(function (a, b) {
        return String(a.created || "").localeCompare(String(b.created || ""));
      });
      return "# Brianna's Reading Room · Notebook\n\n" + entries.map(entryMarkdown).join("\n---\n\n");
    }

    function fallbackCopy(text) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      document.body.removeChild(area);
      return ok;
    }

    if (copyBtn) {
      copyBtn.addEventListener("click", function () {
        flush();
        var entry = active();
        var text = (entry.title ? entry.title + "\n\n" : "") + String(entry.body || "");
        function done(ok) {
          setStatus(ok ? "Copied this entry to the clipboard." : "Couldn't copy. Select the text and copy it instead.");
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(fallbackCopy(text)); });
        } else {
          done(fallbackCopy(text));
        }
      });
    }

    if (downloadBtn) {
      downloadBtn.addEventListener("click", function () {
        flush();
        var blob = new Blob([allMarkdown()], { type: "text/markdown;charset=utf-8" });
        var url = URL.createObjectURL(blob);
        var a = document.createElement("a");
        a.href = url;
        a.download = "reading-room-notebook-" + todayKey() + ".md";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        setStatus("Downloaded all entries as Markdown.");
      });
    }

    var deleteArmed = false;
    var deleteTimer = null;
    if (deleteBtn) {
      deleteBtn.addEventListener("click", function () {
        if (!deleteArmed) {
          deleteArmed = true;
          deleteBtn.textContent = "Delete? Click again";
          if (deleteTimer) window.clearTimeout(deleteTimer);
          deleteTimer = window.setTimeout(function () {
            deleteArmed = false;
            deleteBtn.textContent = "Delete entry";
          }, 5000);
          return;
        }
        if (deleteTimer) window.clearTimeout(deleteTimer);
        if (saveTimer) { window.clearTimeout(saveTimer); saveTimer = null; }
        var entry = active();
        data.entries = data.entries.filter(function (e) { return e.id !== entry.id; });
        if (!data.entries.length) data.entries.push(makeEntry());
        data.activeId = ordered()[0].id;
        save("Entry deleted.");
        renderAll();
      });
    }

    renderAll();
    writeStore(KEY, data);
  })();
})();
