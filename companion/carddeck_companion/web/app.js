/* CardDeck Remote Control — Strict ES5 Legacy Android (API 17 / WebKit 534) Client
 * Zero Fetch, zero Promises, zero ES6 syntax, zero external libraries.
 * Supports:
 * - Touch navigation (Overview <-> 4 fullscreen control views) with zero swipe/drag/sliders.
 * - Instant optimistic feedback + confirmed real OS state returned synchronously on POST /api/cmd.
 * - Stable Audio Mixer ordering & pagination (buttons never jump under user's finger).
 * - DARK / LIGHT instant theme switching (no reload) persisted by companion.
 * - Optional FOLLOW mode when Cardputer is connected; zero dependency/errors when absent.
 */
(function () {
  "use strict";

  var STATE_POLL_MS = 850;
  var SYS_POLL_MS = 2500;
  var XHR_TIMEOUT_MS = 2500;
  var STALE_AFTER_MS = 4500;
  var BACKOFF_STEPS_MS = [1000, 2000, 4000, 8000, 10000];
  var MIXER_PAGE_SIZE = 4;
  var MACRO_KEYS = ["Q", "W", "E", "A", "S", "D"];

  var stateInFlight = false;
  var sysInFlight = false;
  var staticInFlight = false;

  var failCount = 0;
  var lastOkMs = 0;
  var lastStateRev = -1;
  var lastMacrosRev = -1;
  var lastSysRev = -1;
  var lastRefreshSeq = -1;
  var lastArtworkRev = -1;
  var lastCardputerMode = "";

  var latestState = null;
  var latestSys = null;
  var latestStatic = null;

  // Local navigation state: "OVERVIEW" | "MEDIA" | "MIXER" | "SYSTEM" | "MACROS"
  var activeView = "OVERVIEW";
  var mixerPage = 0;
  var macroPage = 0;
  var mixerOrder = [];
  var mixerSlotEls = [];
  var pendingConfirmMacro = null;
  var lastTouchFeedbackUntil = 0;
  var toastTimer = null;
  var currentTheme = "dark";
  var volStep = 5;

  var textCache = {};
  var classCache = {};
  var barCache = {};

  function byId(id) {
    return document.getElementById(id);
  }

  function setText(id, value) {
    var str = (value === null || value === undefined) ? "" : String(value);
    if (textCache[id] === str) {
      return;
    }
    var el = byId(id);
    if (el) {
      el.textContent = str;
      textCache[id] = str;
    }
  }

  function setClass(id, cls) {
    if (classCache[id] === cls) {
      return;
    }
    var el = byId(id);
    if (el) {
      el.className = cls;
      classCache[id] = cls;
    }
  }

  function setHidden(id, hide) {
    var el = byId(id);
    if (!el) return;
    var has = el.className.indexOf("hidden") !== -1;
    if (hide && !has) {
      el.className = el.className ? (el.className + " hidden") : "hidden";
      classCache[id] = el.className;
    } else if (!hide && has) {
      el.className = el.className.replace(/\bhidden\b/g, "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
      classCache[id] = el.className;
    }
  }

  function flashButton(el) {
    if (!el) return;
    var base = el.className.replace(/\bbtn-active\b/g, "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
    el.className = base + " btn-active";
    window.setTimeout(function () {
      el.className = el.className.replace(/\bbtn-active\b/g, "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
    }, 150);
  }

  function showToast(msg, isAmber) {
    var el = byId("footer-toast");
    if (!el) return;
    el.textContent = msg;
    el.className = isAmber ? "footer-right val-amber" : "footer-right";
    if (toastTimer) {
      window.clearTimeout(toastTimer);
    }
    toastTimer = window.setTimeout(function () {
      var target = byId("footer-toast");
      if (target) {
        target.textContent = "READY";
        target.className = "footer-right";
      }
    }, 2600);
  }

  function applyTheme(theme) {
    var t = (theme === "light") ? "light" : "dark";
    if (currentTheme === t && document.body.className.indexOf("theme-" + t) !== -1) {
      return;
    }
    currentTheme = t;
    document.body.className = "theme-" + t;
    setText("btn-theme", t === "light" ? "DARK" : "LIGHT");
  }

  function bindTap(el, handler) {
    if (!el) return;
    var lastFire = 0;
    el.addEventListener("touchstart", function () {
      flashButton(el);
    }, false);
    el.addEventListener("click", function (ev) {
      var now = (new Date()).getTime();
      if (now - lastFire < 180) {
        return;
      }
      lastFire = now;
      flashButton(el);
      if (ev && ev.stopPropagation) {
        ev.stopPropagation();
      }
      handler();
    }, false);
  }

  function renderSegmentedBar(container, totalSegs, pct, forceAmber, useHeat) {
    if (!container) return;
    var id = container.id || "";
    var clamped = pct < 0 ? 0 : (pct > 100 ? 100 : pct);
    var filled = pct < 0 ? 0 : Math.round((clamped * totalSegs) / 100);
    var key = totalSegs + ":" + filled + ":" + (forceAmber ? 1 : 0) + ":" + (useHeat ? 1 : 0);
    if (id && barCache[id] === key) {
      return;
    }

    if (container.childNodes.length !== totalSegs) {
      container.innerHTML = "";
      for (var i = 0; i < totalSegs; i++) {
        var seg = document.createElement("span");
        seg.className = "seg";
        container.appendChild(seg);
      }
    }

    for (var j = 0; j < totalSegs; j++) {
      var node = container.childNodes[j];
      var cls = "seg";
      if (j < filled) {
        if (forceAmber) {
          cls = "seg seg-amber";
        } else if (useHeat) {
          if (pct >= 88) cls = "seg seg-red";
          else if (pct >= 72) cls = "seg seg-amber";
          else cls = "seg seg-green";
        } else {
          cls = "seg seg-green";
        }
      }
      if (node.className !== cls) {
        node.className = cls;
      }
    }

    if (id) {
      barCache[id] = key;
    }
  }

  function formatMmSs(sec) {
    if (sec === null || sec === undefined || sec < 0) return "--:--";
    var s = Math.floor(sec);
    var m = Math.floor(s / 60);
    var rem = s % 60;
    return (m < 10 ? "0" : "") + m + ":" + (rem < 10 ? "0" : "") + rem;
  }

  function formatUptime(sec) {
    if (sec === null || sec === undefined || sec < 0) return "UP --";
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    if (h > 0) return "UP " + h + "h" + (m < 10 ? "0" : "") + m + "m";
    return "UP " + m + "m";
  }

  function formatRate(kbps) {
    if (kbps === null || kbps === undefined || kbps < 0) return "--";
    if (kbps >= 1000) return (kbps / 1000).toFixed(1) + "M";
    return kbps + "K";
  }

  function updateClock() {
    var d = new Date();
    var hh = d.getHours();
    var mm = d.getMinutes();
    setText("clock-text", (hh < 10 ? "0" : "") + hh + ":" + (mm < 10 ? "0" : "") + mm);
  }

  // ================= VIEW NAVIGATION =================
  function setActiveView(viewName) {
    var valid = (viewName === "MEDIA" || viewName === "MIXER" || viewName === "SYSTEM" || viewName === "MACROS")
      ? viewName
      : "OVERVIEW";
    activeView = valid;

    var isOverview = (valid === "OVERVIEW");
    setHidden("view-overview", !isOverview);
    setHidden("view-detail", isOverview);
    setHidden("btn-back-overview", isOverview);
    setHidden("brand-title", !isOverview);
    setText("badge-view", valid);

    setHidden("dt-media", valid !== "MEDIA");
    setHidden("dt-mixer", valid !== "MIXER");
    setHidden("dt-system", valid !== "SYSTEM");
    setHidden("dt-macros", valid !== "MACROS");

    if (latestState) {
      renderState(latestState);
    }
    if (latestSys) {
      renderTelemetry(latestSys);
    }
    if (latestStatic) {
      renderStatic(latestStatic);
    }
  }

  // ================= HTTP GET & AUTHENTICATED POST =================
  function xhrGetJson(url, onOk, onErr) {
    var xhr = new XMLHttpRequest();
    xhr.open("GET", url, true);
    xhr.timeout = XHR_TIMEOUT_MS;
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          onOk(JSON.parse(xhr.responseText));
        } catch (e) {
          onErr("PARSE ERROR");
        }
      } else {
        onErr("HTTP " + (xhr.status || "ERR"));
      }
    };
    xhr.ontimeout = function () { onErr("TIMEOUT"); };
    xhr.onerror = function () { onErr("NET ERROR"); };
    try {
      xhr.send(null);
    } catch (e) {
      onErr("SEND ERROR");
    }
  }

  function postCommand(payload, optimisticMsg, onDone) {
    lastTouchFeedbackUntil = (new Date()).getTime() + 400;
    if (optimisticMsg) {
      showToast(optimisticMsg, false);
    }
    var xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/cmd", true);
    xhr.timeout = 2500;
    xhr.setRequestHeader("Content-Type", "application/json; charset=utf-8");
    xhr.setRequestHeader("X-CardDeck-Requested-With", "CardDeckUI");
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var resp = null;
      try {
        resp = JSON.parse(xhr.responseText);
      } catch (e) {
        resp = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && resp && resp.ok) {
        if (resp.msg) {
          var lat = (typeof resp.latency_ms === "number") ? (" (" + Math.round(resp.latency_ms) + "ms)") : "";
          showToast(resp.msg + lat, false);
        }
        if (resp.state) {
          markServerOk();
          latestState = resp.state;
          lastStateRev = resp.state.rev || lastStateRev;
          renderState(resp.state);
        }
        if (onDone) onDone(true, resp);
      } else {
        var errMsg = (resp && resp.msg) ? resp.msg : ("CMD ERR " + (xhr.status || ""));
        showToast(errMsg, true);
        if (resp && resp.state) {
          latestState = resp.state;
          renderState(resp.state);
        }
        if (onDone) onDone(false, resp);
      }
    };
    xhr.ontimeout = function () {
      showToast("CMD TIMEOUT", true);
      if (onDone) onDone(false, null);
    };
    xhr.onerror = function () {
      showToast("LINK ERROR", true);
      if (onDone) onDone(false, null);
    };
    try {
      xhr.send(JSON.stringify(payload));
    } catch (e) {
      showToast("SEND ERROR", true);
      if (onDone) onDone(false, null);
    }
  }

  // ================= OPTIMISTIC HELPERS =================
  function optimisticMasterVol(delta) {
    if (!latestState || !latestState.audio) return;
    var cur = latestState.audio.master_vol;
    if (cur < 0) return;
    var next = cur + delta;
    if (next < 0) next = 0;
    if (next > 100) next = 100;
    latestState.audio.master_vol = next;
    renderState(latestState);
  }

  function optimisticMasterMute() {
    if (!latestState || !latestState.audio) return;
    latestState.audio.master_mute = !latestState.audio.master_mute;
    renderState(latestState);
  }

  function optimisticAppVol(appId, delta) {
    if (!latestState || !latestState.audio || !latestState.audio.apps) return;
    var apps = latestState.audio.apps;
    for (var i = 0; i < apps.length; i++) {
      if (apps[i].id === appId) {
        var nv = apps[i].vol + delta;
        if (nv < 0) nv = 0;
        if (nv > 100) nv = 100;
        apps[i].vol = nv;
        renderMixerDetail(latestState.audio);
        break;
      }
    }
  }

  function optimisticAppMute(appId) {
    if (!latestState || !latestState.audio || !latestState.audio.apps) return;
    var apps = latestState.audio.apps;
    for (var i = 0; i < apps.length; i++) {
      if (apps[i].id === appId) {
        apps[i].mute = !apps[i].mute;
        renderMixerDetail(latestState.audio);
        break;
      }
    }
  }

  // ================= RENDERERS =================
  function renderMixerOverview(apps) {
    var container = byId("ov-mixer-list");
    if (!container) return;
    if (!apps || apps.length === 0) {
      container.innerHTML = "<div class='mixer-row'><span class='mx-name val-dim'>NO ACTIVE AUDIO APPS</span></div>";
      return;
    }
    var count = apps.length > 4 ? 4 : apps.length;
    var html = "";
    for (var i = 0; i < count; i++) {
      var a = apps[i];
      var pin = a.pin ? "<span class='mx-pin'>*</span>" : "";
      var valTxt = a.mute ? "MUTE" : (a.vol + "%");
      var valCls = a.mute ? "mx-val val-amber" : "mx-val";
      html += "<div class='mixer-row'>"
        + "<span class='mx-name'>" + pin + escapeHtml(a.name) + "</span>"
        + "<span class='seg-bar' id='ovmx_" + i + "'></span>"
        + "<span class='" + valCls + "'>" + valTxt + "</span>"
        + "</div>";
    }
    container.innerHTML = html;
    for (var k = 0; k < count; k++) {
      var bar = byId("ovmx_" + k);
      renderSegmentedBar(bar, 12, apps[k].vol, !!apps[k].mute, false);
    }
  }

  function syncStableMixerOrder(apps) {
    var byIdMap = {};
    var i;
    for (i = 0; i < apps.length; i++) {
      byIdMap[apps[i].id] = apps[i];
    }

    // Keep existing order for still-active apps so buttons NEVER jump under the user's finger
    var nextOrder = [];
    var seen = {};
    for (i = 0; i < mixerOrder.length; i++) {
      var id = mixerOrder[i];
      if (byIdMap[id]) {
        nextOrder.push(id);
        seen[id] = true;
      }
    }
    // Append newly appeared apps at the end
    for (i = 0; i < apps.length; i++) {
      if (!seen[apps[i].id]) {
        nextOrder.push(apps[i].id);
        seen[apps[i].id] = true;
      }
    }
    mixerOrder = nextOrder;

    var ordered = [];
    for (i = 0; i < mixerOrder.length; i++) {
      ordered.push(byIdMap[mixerOrder[i]]);
    }
    return ordered;
  }

  function initMixerSlots() {
    var host = byId("dt-mixer-slots");
    if (!host) return;
    host.innerHTML = "";
    mixerSlotEls = [];

    for (var i = 0; i < MIXER_PAGE_SIZE; i++) {
      (function (slotIdx) {
        var row = document.createElement("div");
        row.className = "mx-ctrl-row hidden";

        var info = document.createElement("div");
        info.className = "mx-ctrl-info";

        var nameEl = document.createElement("span");
        nameEl.className = "mx-ctrl-name";

        var barEl = document.createElement("div");
        barEl.className = "seg-bar seg-bar-mx";
        barEl.id = "mx_slot_bar_" + slotIdx;

        var valEl = document.createElement("span");
        valEl.className = "mx-ctrl-val";

        info.appendChild(nameEl);
        info.appendChild(barEl);
        info.appendChild(valEl);

        var btns = document.createElement("div");
        btns.className = "mx-ctrl-btns";

        var btnDn = document.createElement("button");
        btnDn.type = "button";
        btnDn.className = "mx-btn";
        btnDn.textContent = "-" + volStep + "%";

        var btnUp = document.createElement("button");
        btnUp.type = "button";
        btnUp.className = "mx-btn";
        btnUp.textContent = "+" + volStep + "%";

        var btnMute = document.createElement("button");
        btnMute.type = "button";
        btnMute.className = "mx-btn mx-btn-mute";
        btnMute.textContent = "MUTE";

        btns.appendChild(btnDn);
        btns.appendChild(btnUp);
        btns.appendChild(btnMute);

        var clr = document.createElement("div");
        clr.className = "clearfix";

        row.appendChild(info);
        row.appendChild(btns);
        row.appendChild(clr);
        host.appendChild(row);

        var slot = {
          row: row,
          nameEl: nameEl,
          barEl: barEl,
          valEl: valEl,
          btnDn: btnDn,
          btnUp: btnUp,
          btnMute: btnMute,
          appId: ""
        };
        mixerSlotEls.push(slot);

        bindTap(btnDn, function () {
          if (!slot.appId) return;
          optimisticAppVol(slot.appId, -volStep);
          postCommand({ action: "app_vol", id: slot.appId, delta: -volStep }, null, null);
        });
        bindTap(btnUp, function () {
          if (!slot.appId) return;
          optimisticAppVol(slot.appId, volStep);
          postCommand({ action: "app_vol", id: slot.appId, delta: volStep }, null, null);
        });
        bindTap(btnMute, function () {
          if (!slot.appId) return;
          optimisticAppMute(slot.appId);
          postCommand({ action: "app_mute", id: slot.appId }, null, null);
        });
      })(i);
    }

    var emptyEl = document.createElement("div");
    emptyEl.id = "mx-empty-msg";
    emptyEl.className = "mx-empty hidden";
    emptyEl.textContent = "NO ACTIVE AUDIO APPLICATIONS";
    host.appendChild(emptyEl);
  }

  function renderMixerDetail(audio) {
    var mVol = audio.master_vol;
    var mMute = !!audio.master_mute;
    var mValTxt = mVol < 0 ? "N/A" : (mMute ? "MUTE" : (mVol + "%"));

    renderSegmentedBar(byId("mx-master-bar"), 14, mVol, mMute, false);
    setText("mx-master-val", mValTxt);
    setClass("mx-master-val", mMute ? "mx-ctrl-val val-amber" : "mx-ctrl-val");
    setText("btn-mx-master-mute", mMute ? "UNMUTE" : "MUTE");
    setText("btn-mx-master-dn", "-" + volStep + "%");
    setText("btn-mx-master-up", "+" + volStep + "%");

    var apps = syncStableMixerOrder(audio.apps || []);
    setText("dt-mixer-count", apps.length + (apps.length === 1 ? " APP" : " APPS"));

    var totalPages = apps.length > 0 ? Math.ceil(apps.length / MIXER_PAGE_SIZE) : 1;
    if (mixerPage >= totalPages) mixerPage = totalPages - 1;
    if (mixerPage < 0) mixerPage = 0;

    setText("dt-mixer-page", "PAGE " + (mixerPage + 1) + " / " + totalPages);
    var prevBtn = byId("btn-mx-prev");
    var nextBtn = byId("btn-mx-next");
    if (prevBtn) prevBtn.disabled = (mixerPage <= 0);
    if (nextBtn) nextBtn.disabled = (mixerPage >= totalPages - 1);

    setHidden("mx-empty-msg", apps.length > 0);
    var start = mixerPage * MIXER_PAGE_SIZE;
    for (var i = 0; i < MIXER_PAGE_SIZE; i++) {
      var slot = mixerSlotEls[i];
      if (!slot) continue;
      var app = apps[start + i];
      if (!app) {
        slot.appId = "";
        slot.row.className = "mx-ctrl-row hidden";
      } else {
        slot.appId = app.id;
        slot.row.className = "mx-ctrl-row";
        slot.nameEl.textContent = (app.pin ? "* " : "") + app.name;
        renderSegmentedBar(slot.barEl, 14, app.vol, !!app.mute, false);
        slot.valEl.textContent = app.mute ? "MUTE" : (app.vol + "%");
        slot.valEl.className = app.mute ? "mx-ctrl-val val-amber" : "mx-ctrl-val";
        slot.btnDn.textContent = "-" + volStep + "%";
        slot.btnUp.textContent = "+" + volStep + "%";
        slot.btnMute.textContent = app.mute ? "UNMUTE" : "MUTE";
      }
    }
  }

  function renderProcs(containerId, list, limit) {
    var el = byId(containerId);
    if (!el) return;
    if (!list || list.length === 0) {
      el.innerHTML = "<div class='proc-row'><span class='proc-name'>--</span><span class='proc-stat'>--</span></div>";
      return;
    }
    var n = list.length > limit ? limit : list.length;
    var html = "";
    for (var i = 0; i < n; i++) {
      var p = list[i];
      var cls = i === 0 ? "proc-row proc-row-top" : "proc-row";
      html += "<div class='" + cls + "'>"
        + "<span class='proc-name'>" + escapeHtml(p.n || "?") + "</span>"
        + "<span class='proc-stat'>" + p.c + "% / " + p.m + "M</span>"
        + "</div>";
    }
    el.innerHTML = html;
  }

  function renderMacrosOverview(pages) {
    var strip = byId("ov-macro-strip");
    if (!strip) return;
    if (!pages || pages.length === 0) {
      strip.innerHTML = "<div class='macro-chip'>NO MACROS</div>";
      return;
    }
    var items = pages[0].items || [];
    var html = "";
    var n = items.length > 6 ? 6 : items.length;
    for (var i = 0; i < n; i++) {
      var endCls = ((i + 1) % 3 === 0) ? " macro-chip-end" : "";
      html += "<div class='macro-chip" + endCls + "'><span class='macro-key'>[" + MACRO_KEYS[i] + "]</span>"
        + escapeHtml(items[i].lbl) + "</div>";
    }
    strip.innerHTML = html;
  }

  function renderMacrosDetail(pages) {
    var grid = byId("dt-macro-grid");
    if (!grid) return;
    if (!pages || pages.length === 0) {
      grid.innerHTML = "<div class='mx-empty'>NO MACROS CONFIGURED IN config/macros.json</div>";
      setText("dt-macro-page", "PAGE 0 / 0");
      return;
    }

    if (macroPage >= pages.length) macroPage = pages.length - 1;
    if (macroPage < 0) macroPage = 0;

    var p = pages[macroPage];
    setText("dt-macro-page", "PAGE " + (macroPage + 1) + "/" + pages.length + " : " + (p.name || "").toUpperCase());
    var prevBtn = byId("btn-mac-prev");
    var nextBtn = byId("btn-mac-next");
    if (prevBtn) prevBtn.disabled = (macroPage <= 0);
    if (nextBtn) nextBtn.disabled = (macroPage >= pages.length - 1);

    grid.innerHTML = "";
    var items = p.items || [];
    for (var i = 0; i < items.length && i < 6; i++) {
      (function (item, idx) {
        var btn = document.createElement("button");
        btn.type = "button";
        var cls = "macro-big-btn";
        if ((idx + 1) % 3 === 0) cls += " macro-big-end";
        if (item.confirm) cls += " macro-big-confirm";
        btn.className = cls;

        var lbl = document.createElement("span");
        lbl.className = "macro-big-lbl";
        lbl.textContent = item.lbl;

        var sub = document.createElement("span");
        sub.className = "macro-big-sub";
        sub.textContent = item.confirm ? "[CONFIRMATION REQUIRED]" : ("[" + MACRO_KEYS[idx] + "] TAP TO RUN");

        btn.appendChild(lbl);
        btn.appendChild(sub);
        grid.appendChild(btn);

        bindTap(btn, function () {
          if (item.confirm) {
            openConfirmModal(item);
          } else {
            postCommand({ action: "macro_run", id: item.id, confirmed: false }, "RUN: " + item.lbl, null);
          }
        });
      })(items[i], i);
    }
  }

  function openConfirmModal(item) {
    pendingConfirmMacro = item;
    setText("confirm-label", "EXECUTE '" + item.lbl + "'?");
    setHidden("modal-confirm", false);
  }

  function closeConfirmModal() {
    pendingConfirmMacro = null;
    setHidden("modal-confirm", true);
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderState(data) {
    if (!data) return;
    var disp = data.display || {};
    var dev = data.device || {};
    var audio = data.audio || {};
    var media = data.media || {};
    var ack = data.last_ack || {};

    if (typeof disp.vol_step === "number" && disp.vol_step >= 1 && disp.vol_step <= 20) {
      volStep = disp.vol_step;
    }

    // Theme synchronization (persisted by companion)
    if (disp.theme) {
      applyTheme(disp.theme);
    }

    // Blackout overlay
    setHidden("overlay-blackout", !disp.blackout);

    // Optional Cardputer badge (shown ONLY when Cardputer is connected; zero dependency errors when absent)
    if (dev.connected) {
      setHidden("badge-cp", false);
      setText("badge-cp", "CP:" + (dev.transport || "ON"));
      setClass("badge-cp", "badge badge-green");
    } else {
      setHidden("badge-cp", true);
    }

    // Optional FOLLOW mode driven by Cardputer when connected
    if (dev.connected && disp.view_mode === "FOLLOW" && disp.active_screen) {
      if (disp.active_screen !== lastCardputerMode || activeView !== disp.active_screen) {
        lastCardputerMode = disp.active_screen;
        if (activeView !== disp.active_screen) {
          activeView = disp.active_screen;
          setHidden("view-overview", true);
          setHidden("view-detail", false);
          setHidden("btn-back-overview", false);
          setHidden("brand-title", true);
          setText("badge-view", activeView + " [FOLLOW]");
          setHidden("dt-media", activeView !== "MEDIA");
          setHidden("dt-mixer", activeView !== "MIXER");
          setHidden("dt-system", activeView !== "SYSTEM");
          setHidden("dt-macros", activeView !== "MACROS");
        }
      }
    } else {
      lastCardputerMode = "";
    }

    // Media info
    var st = media.st || "NONE";
    var playSym = st === "PLAY" ? ">" : (st === "PAUSE" ? "||" : (st === "STOP" ? "[]" : "--"));
    var playLabel = st === "PLAY" ? "PLAYING" : (st === "PAUSE" ? "PAUSED" : (st === "STOP" ? "STOPPED" : "IDLE"));
    var title = media.title || "NO ACTIVE MEDIA";
    var artist = media.artist || (st === "NONE" ? "WAITING FOR PLAYBACK" : "");
    var album = media.album || "";
    var appName = (media.app || "").toUpperCase();

    setText("ov-media-app", appName || "TAP TO OPEN");
    setText("ov-media-icon", playSym);
    setClass("ov-media-icon", st === "PAUSE" ? "play-icon play-icon-amber" : "play-icon");
    setText("ov-media-title", title);
    setText("ov-media-artist", artist);

    var pos = typeof media.pos === "number" ? media.pos : -1;
    var dur = typeof media.dur === "number" ? media.dur : -1;
    var hasProg = (dur > 0 && pos >= 0);
    setHidden("ov-prog-wrap", !hasProg);
    setHidden("dt-prog-row", !hasProg);
    if (hasProg) {
      var pctProg = Math.min(100, Math.max(0, Math.round((pos * 100) / dur)));
      var fill = byId("ov-prog-fill");
      if (fill) fill.style.width = pctProg + "%";
      setText("ov-prog-text", formatMmSs(pos) + " / " + formatMmSs(dur));
      setText("dt-prog-cur", formatMmSs(pos));
      setText("dt-prog-dur", formatMmSs(dur));
      renderSegmentedBar(byId("dt-prog-bar"), 24, pctProg, st === "PAUSE", false);
    }

    // Master volume
    var mVol = typeof audio.master_vol === "number" ? audio.master_vol : -1;
    var mMute = !!audio.master_mute;
    var mValTxt = mVol < 0 ? "N/A" : (mMute ? "MUTE" : (mVol + "%"));

    renderSegmentedBar(byId("ov-master-bar"), 18, mVol, mMute, false);
    setText("ov-master-val", mValTxt);
    setClass("ov-master-val", mMute ? "vol-val val-amber" : "vol-val");

    // Detail: Media Deck
    setText("dt-media-app", appName || "SYSTEM AUDIO");
    setText("dt-media-status", playLabel);
    setText("dt-media-title", title);
    setText("dt-media-artist", artist);
    setHidden("dt-media-album", !album);
    setText("dt-media-album", album);

    var artRev = typeof media.art_rev === "number" ? media.art_rev : 0;
    if (artRev !== lastArtworkRev) {
      lastArtworkRev = artRev;
      var artImg = byId("dt-art-img");
      if (artRev > 0 && artImg) {
        artImg.src = "/api/artwork?rev=" + artRev;
        setHidden("dt-art-box", false);
      } else {
        setHidden("dt-art-box", true);
        if (artImg) artImg.src = "";
      }
    }

    renderSegmentedBar(byId("dt-master-bar"), 20, mVol, mMute, false);
    setText("dt-master-val", mValTxt);
    setClass("dt-master-val", mMute ? "vol-val vol-val-xl val-amber" : "vol-val vol-val-xl");
    setText("btn-media-play", st === "PLAY" ? "|| PAUSE" : "> PLAY");
    setText("btn-vol-down", "VOL -" + volStep + "%");
    setText("btn-vol-up", "VOL +" + volStep + "%");
    setText("btn-vol-mute", mMute ? "UNMUTE" : "MUTE");
    setClass("btn-vol-mute", mMute ? "ctrl-btn ctrl-3 ctrl-muted" : "ctrl-btn ctrl-3");

    // Mixer (Overview + Detail)
    var apps = audio.apps || [];
    setText("ov-mixer-count", apps.length + (apps.length === 1 ? " APP" : " APPS"));
    if (activeView === "OVERVIEW") {
      renderMixerOverview(apps);
    } else if (activeView === "MIXER") {
      renderMixerDetail(audio);
    }

    // Last macro ack
    var ackTxt = ack.msg ? ack.msg : "TAP TO OPEN";
    setText("ov-macro-ack", ackTxt);
    setText("dt-macro-ack", ack.msg ? ack.msg : "READY");
    var ackCls = (ack.msg && !ack.ok) ? "hdr-tag tag-amber" : "hdr-tag";
    setClass("ov-macro-ack", ackCls);
    setClass("dt-macro-ack", ackCls);
  }

  function renderTelemetry(data) {
    if (!data || !data.sys) return;
    var s = data.sys;
    if (!s.valid) return;

    var upTxt = formatUptime(s.up);
    setText("ov-sys-up", upTxt);
    setText("dt-sys-up", upTxt);

    var cpuTxt = s.cpu >= 0 ? (s.cpu + "%") : "N/A";
    var gpuTxt = s.gpu >= 0 ? (s.gpu + "%" + (s.gtemp >= 0 ? (" " + s.gtemp + "C") : "")) : "N/A";
    var ramTxt = s.ram >= 0 ? (s.ram + "% " + Math.round(s.ram_u) + "/" + Math.round(s.ram_t) + "G") : "N/A";
    var dskTxt = s.disk_p >= 0 ? (s.disk_p + "% " + s.disk_f + "Gf") : "N/A";

    renderSegmentedBar(byId("ov-cpu-bar"), 14, s.cpu, false, true);
    renderSegmentedBar(byId("ov-gpu-bar"), 14, s.gpu, false, true);
    renderSegmentedBar(byId("ov-ram-bar"), 14, s.ram, false, true);
    renderSegmentedBar(byId("ov-dsk-bar"), 14, s.disk_p, false, true);
    setText("ov-cpu-val", cpuTxt);
    setText("ov-gpu-val", gpuTxt);
    setText("ov-ram-val", ramTxt);
    setText("ov-dsk-val", dskTxt);

    var netTxt = "NET D:" + formatRate(s.rx) + " U:" + formatRate(s.tx);
    var tmpTxt = "TMP C:" + (s.ctemp >= 0 ? (s.ctemp + "C") : "N/A")
      + " G:" + (s.gtemp >= 0 ? (s.gtemp + "C") : "N/A");
    setText("ov-net-text", netTxt);
    setText("ov-tmp-text", tmpTxt);

    if (activeView === "SYSTEM") {
      renderSegmentedBar(byId("dt-cpu-bar"), 14, s.cpu, false, true);
      renderSegmentedBar(byId("dt-gpu-bar"), 14, s.gpu, false, true);
      renderSegmentedBar(byId("dt-ram-bar"), 14, s.ram, false, true);
      renderSegmentedBar(byId("dt-dsk-bar"), 14, s.disk_p, false, true);
      setText("dt-cpu-val", cpuTxt);
      setText("dt-gpu-val", gpuTxt);
      setText("dt-ram-val", ramTxt);
      setText("dt-dsk-val", dskTxt);
      setText("dt-net-text", netTxt);
      setText("dt-tmp-text", tmpTxt);
      renderProcs("dt-procs-list", s.top || [], 8);
    }
  }

  function renderStatic(data) {
    if (!data) return;
    var pages = (data.macros && data.macros.pages) ? data.macros.pages : [];
    renderMacrosOverview(pages);
    renderMacrosDetail(pages);

    var srv = data.server || {};
    var ipStr = (srv.ips && srv.ips.length > 0) ? srv.ips[0] : window.location.hostname;
    var hostLine = "HOST: " + (srv.host || "LOCAL") + " (" + ipStr + ":" + (srv.port || 47321) + ") v" + (srv.version || "0.6");
    setText("footer-host", hostLine);
    setText("dt-sys-host", hostLine + "  |  OS: " + (srv.os || "?").toUpperCase());
  }

  // ================= POLLING & RECOVERY =================
  function markServerOk() {
    failCount = 0;
    lastOkMs = (new Date()).getTime();
    setHidden("overlay-offline", true);
    setHidden("badge-stale", true);
    setText("badge-server", "LIVE");
    setClass("badge-server", "badge badge-green");
  }

  function markServerFail(reason) {
    failCount += 1;
    var idx = failCount - 1;
    if (idx >= BACKOFF_STEPS_MS.length) idx = BACKOFF_STEPS_MS.length - 1;
    var delayMs = BACKOFF_STEPS_MS[idx];

    setText("badge-server", "OFFLINE");
    setClass("badge-server", "badge badge-red");
    setHidden("badge-stale", false);

    if (failCount >= 3) {
      setText("offline-reason", "CONNECTION LOST (" + reason + ") — AUTO RECOVERY ACTIVE");
      setText("offline-retry", "RETRYING IN " + Math.round(delayMs / 1000) + "s (ATTEMPT #" + failCount + ")");
      setHidden("overlay-offline", false);
    }
    return delayMs;
  }

  function pollStatic() {
    if (staticInFlight) return;
    staticInFlight = true;
    xhrGetJson("/api/static", function (data) {
      staticInFlight = false;
      latestStatic = data;
      lastMacrosRev = data.macros_rev || 0;
      renderStatic(data);
    }, function () {
      staticInFlight = false;
    });
  }

  function pollState() {
    if (stateInFlight) return;
    stateInFlight = true;
    xhrGetJson("/api/state", function (data) {
      stateInFlight = false;
      markServerOk();

      var nowMs = (new Date()).getTime();
      var macrosRev = data.macros_rev || 0;
      var refreshSeq = (data.display && data.display.refresh_seq) || 0;

      if (latestStatic === null || macrosRev !== lastMacrosRev || refreshSeq !== lastRefreshSeq) {
        lastRefreshSeq = refreshSeq;
        pollStatic();
      }

      if (nowMs >= lastTouchFeedbackUntil) {
        if (data.rev !== lastStateRev || latestState === null) {
          lastStateRev = data.rev;
          latestState = data;
          renderState(data);
        }
      }
      window.setTimeout(pollState, STATE_POLL_MS);
    }, function (reason) {
      stateInFlight = false;
      var nextDelay = markServerFail(reason);
      window.setTimeout(pollState, nextDelay);
    });
  }

  function pollTelemetry() {
    if (sysInFlight) return;
    if (failCount >= 2) {
      window.setTimeout(pollTelemetry, SYS_POLL_MS * 2);
      return;
    }
    sysInFlight = true;
    xhrGetJson("/api/telemetry", function (data) {
      sysInFlight = false;
      if (data.rev !== lastSysRev || latestSys === null) {
        lastSysRev = data.rev;
        latestSys = data;
        renderTelemetry(data);
      }
      window.setTimeout(pollTelemetry, SYS_POLL_MS);
    }, function () {
      sysInFlight = false;
      window.setTimeout(pollTelemetry, SYS_POLL_MS * 2);
    });
  }

  function checkStale() {
    if (lastOkMs > 0) {
      var age = (new Date()).getTime() - lastOkMs;
      setHidden("badge-stale", age < STALE_AFTER_MS);
    }
  }

  // ================= WIRE TOUCH CONTROLS =================
  function wireControls() {
    initMixerSlots();

    // Overview cards -> fullscreen detail views
    bindTap(byId("card-media"), function () { setActiveView("MEDIA"); });
    bindTap(byId("card-mixer"), function () { setActiveView("MIXER"); });
    bindTap(byId("card-system"), function () { setActiveView("SYSTEM"); });
    bindTap(byId("card-macros"), function () { setActiveView("MACROS"); });

    // Top bar controls
    bindTap(byId("btn-back-overview"), function () {
      setActiveView("OVERVIEW");
      if (latestState && latestState.display && latestState.display.view_mode === "FOLLOW") {
        postCommand({ action: "display_cmd", cmd: "overview" }, null, null);
      }
    });
    bindTap(byId("btn-theme"), function () {
      var nextTheme = (currentTheme === "dark") ? "light" : "dark";
      applyTheme(nextTheme);
      postCommand({ action: "display_cmd", cmd: "set_theme", value: nextTheme }, "THEME: " + nextTheme.toUpperCase(), null);
    });
    bindTap(byId("btn-blackout"), function () {
      setHidden("overlay-blackout", false);
      postCommand({ action: "display_cmd", cmd: "set_blackout", value: "true" }, null, null);
    });
    bindTap(byId("btn-refresh"), function () {
      lastStateRev = -1;
      lastSysRev = -1;
      pollStatic();
      postCommand({ action: "display_cmd", cmd: "refresh" }, "SYNCING...", null);
    });

    // Blackout single-tap wake (works with zero Cardputer!)
    bindTap(byId("overlay-blackout"), function () {
      setHidden("overlay-blackout", true);
      if (latestState && latestState.display) {
        latestState.display.blackout = false;
      }
      postCommand({ action: "display_cmd", cmd: "set_blackout", value: "false" }, "WAKE", null);
    });

    // Media Deck controls
    bindTap(byId("btn-media-prev"), function () {
      postCommand({ action: "media_prev" }, "PREV TRACK", null);
    });
    bindTap(byId("btn-media-play"), function () {
      postCommand({ action: "media_play_pause" }, "PLAY / PAUSE", null);
    });
    bindTap(byId("btn-media-next"), function () {
      postCommand({ action: "media_next" }, "NEXT TRACK", null);
    });
    bindTap(byId("btn-vol-down"), function () {
      optimisticMasterVol(-volStep);
      postCommand({ action: "master_vol", delta: -volStep }, null, null);
    });
    bindTap(byId("btn-vol-mute"), function () {
      optimisticMasterMute();
      postCommand({ action: "master_mute" }, null, null);
    });
    bindTap(byId("btn-vol-up"), function () {
      optimisticMasterVol(volStep);
      postCommand({ action: "master_vol", delta: volStep }, null, null);
    });

    // Audio Mixer Master & pagination controls
    bindTap(byId("btn-mx-master-dn"), function () {
      optimisticMasterVol(-volStep);
      postCommand({ action: "master_vol", delta: -volStep }, null, null);
    });
    bindTap(byId("btn-mx-master-up"), function () {
      optimisticMasterVol(volStep);
      postCommand({ action: "master_vol", delta: volStep }, null, null);
    });
    bindTap(byId("btn-mx-master-mute"), function () {
      optimisticMasterMute();
      postCommand({ action: "master_mute" }, null, null);
    });
    bindTap(byId("btn-mx-prev"), function () {
      if (mixerPage > 0) {
        mixerPage -= 1;
        if (latestState && latestState.audio) renderMixerDetail(latestState.audio);
      }
    });
    bindTap(byId("btn-mx-next"), function () {
      mixerPage += 1;
      if (latestState && latestState.audio) renderMixerDetail(latestState.audio);
    });

    // Macros pagination controls
    bindTap(byId("btn-mac-prev"), function () {
      if (macroPage > 0) {
        macroPage -= 1;
        if (latestStatic && latestStatic.macros) renderMacrosDetail(latestStatic.macros.pages);
      }
    });
    bindTap(byId("btn-mac-next"), function () {
      macroPage += 1;
      if (latestStatic && latestStatic.macros) renderMacrosDetail(latestStatic.macros.pages);
    });

    // Confirmation modal
    bindTap(byId("btn-confirm-cancel"), function () {
      closeConfirmModal();
    });
    bindTap(byId("btn-confirm-ok"), function () {
      var item = pendingConfirmMacro;
      closeConfirmModal();
      if (item) {
        postCommand({ action: "macro_run", id: item.id, confirmed: true }, "RUN: " + item.lbl, null);
      }
    });
  }

  wireControls();
  updateClock();
  window.setInterval(updateClock, 5000);
  window.setInterval(checkStale, 1000);

  pollStatic();
  pollState();
  window.setTimeout(pollTelemetry, 350);
})();
