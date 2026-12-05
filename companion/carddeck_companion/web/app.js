/* CardDeck Studio Client (v0.7.0) — Strict ES5 Legacy Android 4.2.2 (WebKit 534)
 * Zero Fetch, zero Promises, zero frameworks, zero external dependencies.
 * Features:
 * - Authoritative Companion Clock & Date (immune to Android 4.2.2 obsolete Brazilian DST tzdata).
 * - Smooth local 1s timeline interpolation (Play/Pause/Seek/Track-change/Reconnect safe) + click-to-seek.
 * - Optimized cached album artwork with elegant SVG fallback when unavailable.
 * - Asymmetric Bento Overview with immediate transport, volume & macro controls + 4 fullscreen views.
 * - Themes: Dark (Obsidian Studio), Light (Matte Paper), Retro (Classic CRT) + 4 selectable Accents.
 * - Coexists seamlessly with both Touchscreen and native Mouse Bridge.
 */
(function () {
  "use strict";

  var STATE_POLL_MS = 900;
  var SYS_POLL_MS = 2500;
  var XHR_TIMEOUT_MS = 2500;
  var STALE_AFTER_MS = 4500;
  var BACKOFF_STEPS_MS = [1000, 2000, 4000, 8000, 10000];
  var MIXER_PAGE_SIZE = 4;

  var WEEKDAYS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "S\u00e1b"];
  var MONTHS = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"];

  var ICO_PLAY = "<svg viewBox='0 0 24 24' width='24' height='24' class='ico'><path fill='currentColor' d='M8 5v14l11-7z'/></svg>";
  var ICO_PAUSE = "<svg viewBox='0 0 24 24' width='24' height='24' class='ico'><path fill='currentColor' d='M6 5h4v14H6zm8 0h4v14h-4z'/></svg>";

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

  // Authoritative host clock synchronization (fixes Android 4.2.2 tzdata +1h DST bug)
  var clockSynced = false;
  var clockSkewMs = 0;
  var clockUtcOffsetMin = -180;

  // Live timeline interpolation state
  var tlAnchorPos = -1;
  var tlAnchorServerMs = 0;
  var tlDur = -1;
  var tlRate = 1.0;
  var tlValid = false;
  var tlCanSeek = false;
  var tlPlaying = false;

  var activeView = "OVERVIEW";
  var mixerPage = 0;
  var macroPage = 0;
  var mixerOrder = [];
  var mixerSlotEls = [];
  var pendingConfirmMacro = null;
  var lastTouchFeedbackUntil = 0;
  var toastTimer = null;
  var currentTheme = "dark";
  var currentAccent = "amber";
  var volStep = 5;
  var tabletBrightness = 40;
  var lastSleepDim = false;

  var textCache = {};
  var classCache = {};
  var widthCache = {};

  function byId(id) {
    return document.getElementById(id);
  }

  function setText(id, value) {
    var str = (value === null || value === undefined) ? "" : String(value);
    if (textCache[id] === str) return;
    var el = byId(id);
    if (el) {
      el.textContent = str;
      textCache[id] = str;
    }
  }

  function setClass(id, cls) {
    if (classCache[id] === cls) return;
    var el = byId(id);
    if (el) {
      el.className = cls;
      classCache[id] = cls;
    }
  }

  function setBar(id, pct, colorCls) {
    var el = byId(id);
    if (!el) return;
    var clamped = pct < 0 ? 0 : (pct > 100 ? 100 : Math.round(pct));
    var wStr = clamped + "%";
    if (widthCache[id] !== wStr) {
      el.style.width = wStr;
      widthCache[id] = wStr;
    }
    if (colorCls) {
      var fullCls = "bar-fill " + colorCls;
      if (classCache[id] !== fullCls) {
        el.className = fullCls;
        classCache[id] = fullCls;
      }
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
    }, 140);
  }

  function showToast(msg, isWarn) {
    var el = byId("header-toast");
    if (!el) return;
    el.textContent = msg;
    el.className = isWarn ? "header-toast chip-warn" : "header-toast";
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      setHidden("header-toast", true);
    }, 2400);
  }

  function applyAppearance(theme, accent) {
    var t = (theme === "light" || theme === "retro") ? theme : "dark";
    var a = (accent === "mint" || accent === "red" || accent === "blue") ? accent : "amber";
    var bodyCls = "theme-" + t + " accent-" + a;
    if (document.body.className !== bodyCls) {
      document.body.className = bodyCls;
    }
    currentTheme = t;
    currentAccent = a;
    var nextLabel = (t === "dark") ? "Light" : (t === "light" ? "Retro" : "Dark");
    setText("btn-theme", nextLabel);
  }

  function bindTap(el, handler) {
    if (!el) return;
    var lastFire = 0;
    el.addEventListener("touchstart", function () {
      flashButton(el);
    }, false);
    el.addEventListener("click", function (ev) {
      var now = (new Date()).getTime();
      if (now - lastFire < 170) return;
      lastFire = now;
      flashButton(el);
      if (ev && ev.stopPropagation) ev.stopPropagation();
      handler(ev);
    }, false);
  }

  function heatColor(pct) {
    if (pct < 0) return "bar-muted";
    if (pct >= 88) return "bar-danger";
    if (pct >= 72) return "bar-warn";
    return "bar-accent";
  }

  function formatMmSs(sec) {
    if (sec === null || sec === undefined || sec < 0 || isNaN(sec)) return "--:--";
    var s = Math.floor(sec);
    var m = Math.floor(s / 60);
    var rem = s % 60;
    return (m < 10 ? "0" : "") + m + ":" + (rem < 10 ? "0" : "") + rem;
  }

  function formatUptime(sec) {
    if (sec === null || sec === undefined || sec < 0) return "Up --";
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    if (h > 0) return "Up " + h + "h " + (m < 10 ? "0" : "") + m + "m";
    return "Up " + m + "m";
  }

  function formatRate(kbps) {
    if (kbps === null || kbps === undefined || kbps < 0) return "--";
    if (kbps >= 1000) return (kbps / 1000).toFixed(1) + "M";
    return kbps + "K";
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ================= AUTHORITATIVE CLOCK (COMPANION REFERENCE) =================
  function syncClockFromServer(clockObj) {
    if (!clockObj || typeof clockObj.epoch_ms !== "number") return;
    clockSkewMs = clockObj.epoch_ms - (new Date()).getTime();
    if (typeof clockObj.utc_offset_min === "number") {
      clockUtcOffsetMin = clockObj.utc_offset_min;
    }
    clockSynced = true;
    renderClock();
  }

  function getSyncedServerMs() {
    return (new Date()).getTime() + (clockSynced ? clockSkewMs : 0);
  }

  function renderClock() {
    var utcMs = getSyncedServerMs();
    if (clockSynced) {
      // Shift by host PC UTC offset and read UTC fields -> 100% immune to Android 4.2.2 tzdata
      var shifted = new Date(utcMs + (clockUtcOffsetMin * 60000));
      var hh = shifted.getUTCHours();
      var mm = shifted.getUTCMinutes();
      var wd = WEEKDAYS[shifted.getUTCDay()];
      var dd = shifted.getUTCDate();
      var mo = MONTHS[shifted.getUTCMonth()];
      setText("clock-time", (hh < 10 ? "0" : "") + hh + ":" + (mm < 10 ? "0" : "") + mm);
      setText("clock-date", wd + ", " + (dd < 10 ? "0" : "") + dd + " " + mo);
    } else {
      var d = new Date();
      var lh = d.getHours();
      var lm = d.getMinutes();
      setText("clock-time", (lh < 10 ? "0" : "") + lh + ":" + (lm < 10 ? "0" : "") + lm);
      setText("clock-date", WEEKDAYS[d.getDay()] + ", " + d.getDate() + " " + MONTHS[d.getMonth()]);
    }
  }

  // ================= SMOOTH LOCAL TIMELINE INTERPOLATION =================
  function renderTimelineTick() {
    if (!tlValid || tlDur <= 0) {
      setBar("ov-prog-fill", 0, "bar-muted");
      setBar("dt-prog-fill", 0, "bar-muted");
      setText("ov-prog-cur", "--:--");
      setText("ov-prog-dur", "--:--");
      setText("dt-prog-cur", "--:--");
      setText("dt-prog-dur", "No timeline");
      setHidden("dt-seek-hint", true);
      return;
    }

    var pos = tlAnchorPos;
    if (tlPlaying && tlAnchorServerMs > 0) {
      var elapsedSec = (getSyncedServerMs() - tlAnchorServerMs) / 1000.0;
      if (elapsedSec > 0 && elapsedSec < (tlDur + 10)) {
        pos = tlAnchorPos + (elapsedSec * tlRate);
      }
    }
    if (pos < 0) pos = 0;
    if (pos > tlDur) pos = tlDur;

    var pct = (pos * 100.0) / tlDur;
    var barCls = tlPlaying ? "bar-accent" : "bar-muted";
    setBar("ov-prog-fill", pct, barCls);
    setBar("dt-prog-fill", pct, barCls);

    var curStr = formatMmSs(pos);
    var durStr = formatMmSs(tlDur);
    setText("ov-prog-cur", curStr);
    setText("ov-prog-dur", durStr);
    setText("dt-prog-cur", curStr);
    setText("dt-prog-dur", durStr);
    setHidden("dt-seek-hint", !tlCanSeek);
  }

  // ================= MACRO & APP ICONS (INLINE LIGHTWEIGHT SVG) =================
  function getMacroSvg(item) {
    var t = (item.type || "").toLowerCase();
    var id = (item.id || "").toLowerCase();
    var path = "M13 2L3 14h7l-1 8 10-12h-7z"; // bolt default
    if (t === "mic_mute" || id.indexOf("mic") !== -1) {
      path = "M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z";
    } else if (t === "screenshot" || id.indexOf("shot") !== -1) {
      path = "M4 7h3l2-2h6l2 2h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zm8 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8z";
    } else if (t === "lock_screen" || id.indexOf("lock") !== -1) {
      path = "M17 9h-1V7a4 4 0 0 0-8 0v2H7a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2zm-7-2a2 2 0 0 1 4 0v2h-4V7z";
    } else if (t === "desktop_prev") {
      path = "M15.41 7.41L14 6l-6 6 6 6 1.41-1.41L10.83 12z";
    } else if (t === "desktop_next") {
      path = "M8.59 16.59L10 18l6-6-6-6-1.41 1.41L13.17 12z";
    } else if (t === "switch_window") {
      path = "M4 6h12v10H4V6zm4 12h12V8h-2v8H8v2z";
    } else if (id.indexOf("term") !== -1) {
      path = "M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zm3 5l3 2.5L7 15h2l3-2.5L9 10H7zm6 4h4v1.5h-4V14z";
    } else if (t === "open_url") {
      path = "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm7 9h-3.1a14 14 0 0 0-1.2-5 8 8 0 0 1 4.3 5zM12 4.1c.9 1.3 1.6 3 1.9 4.9h-3.8c.3-1.9 1-3.6 1.9-4.9zM5 13h3.1c.2 1.8.6 3.5 1.2 5A8 8 0 0 1 5 13zm3.1-2H5a8 8 0 0 1 4.3-5 14 14 0 0 0-1.2 5zm3.9 8.9c-.9-1.3-1.6-3-1.9-4.9h3.8c-.3 1.9-1 3.6-1.9 4.9zm2.7-1.9c.6-1.5 1-3.2 1.2-5H19a8 8 0 0 1-4.3 5z";
    } else if (id.indexOf("file") !== -1) {
      path = "M10 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8l-2-2z";
    } else if (t === "run_script") {
      path = "M8 7l-5 5 5 5 1.4-1.4L5.8 12l3.6-3.6L8 7zm8 0l-1.4 1.4 3.6 3.6-3.6 3.6L16 17l5-5-5-5z";
    }
    return "<svg viewBox='0 0 24 24' width='26' height='26' class='ico'><path fill='currentColor' d='" + path + "'/></svg>";
  }

  function getAppGlyph(name) {
    if (!name) return "?";
    var up = name.toUpperCase();
    if (up.indexOf("SPOTIFY") !== -1) return "S";
    if (up.indexOf("FIREFOX") !== -1) return "F";
    if (up.indexOf("CHROME") !== -1) return "C";
    if (up.indexOf("DISCORD") !== -1) return "D";
    if (up.indexOf("SYSTEM") !== -1) return "SYS";
    return up.charAt(0);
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
    setHidden("view-title", isOverview);

    var titles = { MEDIA: "Media", MIXER: "Audio Mixer", SYSTEM: "System Monitor", MACROS: "Macros" };
    if (!isOverview) {
      setText("view-title", titles[valid] || valid);
    }

    setHidden("dt-media", valid !== "MEDIA");
    setHidden("dt-mixer", valid !== "MIXER");
    setHidden("dt-system", valid !== "SYSTEM");
    setHidden("dt-macros", valid !== "MACROS");

    if (latestState) renderState(latestState);
    if (latestSys) renderTelemetry(latestSys);
    if (latestStatic) renderStatic(latestStatic);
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
    lastTouchFeedbackUntil = (new Date()).getTime() + 350;
    if (optimisticMsg) showToast(optimisticMsg, false);

    var xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/cmd", true);
    xhr.timeout = 2500;
    xhr.setRequestHeader("Content-Type", "application/json; charset=utf-8");
    xhr.setRequestHeader("X-CardDeck-Requested-With", "CardDeckUI");
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var resp = null;
      try { resp = JSON.parse(xhr.responseText); } catch (e) { resp = null; }
      if (xhr.status >= 200 && xhr.status < 300 && resp && resp.ok) {
        if (resp.msg) showToast(resp.msg, false);
        if (resp.state) {
          markServerOk();
          latestState = resp.state;
          lastStateRev = resp.state.rev || lastStateRev;
          renderState(resp.state);
        }
        if (onDone) onDone(true, resp);
      } else {
        var errMsg = (resp && resp.msg) ? resp.msg : ("Error " + (xhr.status || ""));
        showToast(errMsg, true);
        if (resp && resp.state) {
          latestState = resp.state;
          renderState(resp.state);
        }
        if (onDone) onDone(false, resp);
      }
    };
    xhr.ontimeout = function () {
      showToast("Timeout", true);
      if (onDone) onDone(false, null);
    };
    xhr.onerror = function () {
      showToast("Link error", true);
      if (onDone) onDone(false, null);
    };
    try {
      xhr.send(JSON.stringify(payload));
    } catch (e) {
      showToast("Send error", true);
      if (onDone) onDone(false, null);
    }
  }

  // ================= OPTIMISTIC UPDATES =================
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

  // ================= MIXER SLOTS (STABLE ORDER, ZERO DOM THRASH) =================
  function syncStableMixerOrder(apps) {
    var map = {};
    var i;
    for (i = 0; i < apps.length; i++) map[apps[i].id] = apps[i];

    var nextOrder = [];
    var seen = {};
    for (i = 0; i < mixerOrder.length; i++) {
      var id = mixerOrder[i];
      if (map[id]) {
        nextOrder.push(id);
        seen[id] = true;
      }
    }
    for (i = 0; i < apps.length; i++) {
      if (!seen[apps[i].id]) {
        nextOrder.push(apps[i].id);
        seen[apps[i].id] = true;
      }
    }
    mixerOrder = nextOrder;

    var ordered = [];
    for (i = 0; i < mixerOrder.length; i++) ordered.push(map[mixerOrder[i]]);
    return ordered;
  }

  function initMixerSlots() {
    var host = byId("dt-mixer-slots");
    if (!host) return;
    host.innerHTML = "";
    mixerSlotEls = [];

    for (var i = 0; i < MIXER_PAGE_SIZE; i++) {
      (function () {
        var row = document.createElement("div");
        row.className = "ch-row hidden";

        var idBox = document.createElement("div");
        idBox.className = "ch-id";
        var icoEl = document.createElement("span");
        icoEl.className = "app-ico";
        var nameEl = document.createElement("span");
        nameEl.className = "ch-name";
        idBox.appendChild(icoEl);
        idBox.appendChild(nameEl);

        var meterWrap = document.createElement("div");
        meterWrap.className = "ch-meter";
        var track = document.createElement("div");
        track.className = "bar-track bar-track-lg";
        var fill = document.createElement("div");
        fill.className = "bar-fill bar-accent";
        track.appendChild(fill);
        meterWrap.appendChild(track);

        var valEl = document.createElement("span");
        valEl.className = "ch-val mono";

        var btns = document.createElement("div");
        btns.className = "ch-btns";
        var btnDn = document.createElement("button");
        btnDn.type = "button";
        btnDn.className = "btn-ctl ch-btn";
        var btnUp = document.createElement("button");
        btnUp.type = "button";
        btnUp.className = "btn-ctl ch-btn";
        var btnMute = document.createElement("button");
        btnMute.type = "button";
        btnMute.className = "btn-ctl ch-btn ch-btn-mute";
        btns.appendChild(btnDn);
        btns.appendChild(btnUp);
        btns.appendChild(btnMute);

        var clr = document.createElement("div");
        clr.className = "clearfix";

        row.appendChild(idBox);
        row.appendChild(meterWrap);
        row.appendChild(valEl);
        row.appendChild(btns);
        row.appendChild(clr);
        host.appendChild(row);

        var slot = {
          row: row, icoEl: icoEl, nameEl: nameEl, fillEl: fill, valEl: valEl,
          btnDn: btnDn, btnUp: btnUp, btnMute: btnMute, appId: ""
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
      })();
    }

    var emptyEl = document.createElement("div");
    emptyEl.id = "mx-empty-msg";
    emptyEl.className = "mx-empty hidden";
    emptyEl.textContent = "No active audio applications";
    host.appendChild(emptyEl);
  }

  function renderMixerOverview(apps) {
    var container = byId("ov-mixer-list");
    if (!container) return;
    if (!apps || apps.length === 0) {
      container.innerHTML = "<div class='ov-mx-row'><span class='ov-mx-name'>No active apps</span></div>";
      return;
    }
    var n = apps.length > 3 ? 3 : apps.length;
    var html = "";
    for (var i = 0; i < n; i++) {
      var a = apps[i];
      var pct = a.vol < 0 ? 0 : (a.vol > 100 ? 100 : a.vol);
      var fillCls = a.mute ? "bar-fill bar-muted" : "bar-fill bar-accent";
      var valTxt = a.mute ? "MUTE" : (pct + "%");
      html += "<div class='ov-mx-row'>"
        + "<span class='ov-mx-name'>" + escapeHtml(a.name) + "</span>"
        + "<div class='ov-mx-bar'><div class='bar-track bar-track-sm'><div class='" + fillCls + "' style='width:" + pct + "%'></div></div></div>"
        + "<span class='ov-mx-val mono'>" + valTxt + "</span>"
        + "</div>";
    }
    container.innerHTML = html;
  }

  function renderMixerDetail(audio) {
    var mVol = audio.master_vol;
    var mMute = !!audio.master_mute;
    var mTxt = mVol < 0 ? "N/A" : (mMute ? "MUTE" : (mVol + "%"));

    setBar("mx-master-fill", mVol, mMute ? "bar-muted" : "bar-accent");
    setText("mx-master-val", mTxt);
    setText("btn-mx-master-dn", "-" + volStep + "%");
    setText("btn-mx-master-up", "+" + volStep + "%");
    setText("btn-mx-master-mute", mMute ? "Unmute" : "Mute");
    setClass("btn-mx-master-mute", mMute ? "btn-ctl ch-btn btn-muted" : "btn-ctl ch-btn ch-btn-mute");

    var apps = syncStableMixerOrder(audio.apps || []);
    setText("dt-mixer-count", apps.length + (apps.length === 1 ? " app" : " apps"));

    var totalPages = apps.length > 0 ? Math.ceil(apps.length / MIXER_PAGE_SIZE) : 1;
    if (mixerPage >= totalPages) mixerPage = totalPages - 1;
    if (mixerPage < 0) mixerPage = 0;

    setText("dt-mixer-page", "Page " + (mixerPage + 1) + " / " + totalPages);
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
        slot.row.className = "ch-row hidden";
      } else {
        slot.appId = app.id;
        slot.row.className = "ch-row";
        slot.icoEl.textContent = getAppGlyph(app.name);
        slot.nameEl.textContent = (app.pin ? "\u2605 " : "") + app.name;
        slot.fillEl.style.width = Math.max(0, Math.min(100, app.vol)) + "%";
        slot.fillEl.className = app.mute ? "bar-fill bar-muted" : "bar-fill bar-accent";
        slot.valEl.textContent = app.mute ? "MUTE" : (app.vol + "%");
        slot.btnDn.textContent = "-" + volStep + "%";
        slot.btnUp.textContent = "+" + volStep + "%";
        slot.btnMute.textContent = app.mute ? "Unmute" : "Mute";
        slot.btnMute.className = app.mute ? "btn-ctl ch-btn btn-muted" : "btn-ctl ch-btn ch-btn-mute";
      }
    }
  }

  // ================= MACROS RENDERERS =================
  function openConfirmModal(item) {
    pendingConfirmMacro = item;
    setText("confirm-label", "Execute '" + item.lbl + "'?");
    setHidden("modal-confirm", false);
  }

  function closeConfirmModal() {
    pendingConfirmMacro = null;
    setHidden("modal-confirm", true);
  }

  function triggerMacroItem(item) {
    if (item.confirm) {
      openConfirmModal(item);
    } else {
      postCommand({ action: "macro_run", id: item.id, confirmed: false }, item.lbl, null);
    }
  }

  function renderMacrosOverview(pages) {
    var grid = byId("ov-macro-grid");
    if (!grid) return;
    grid.innerHTML = "";
    if (!pages || pages.length === 0) {
      grid.innerHTML = "<div class='mx-empty'>No macros</div>";
      return;
    }
    var items = pages[0].items || [];
    var n = items.length > 6 ? 6 : items.length;
    for (var i = 0; i < n; i++) {
      (function (item, idx) {
        var btn = document.createElement("button");
        btn.type = "button";
        var cls = "btn-ctl ov-mac-btn";
        if ((idx + 1) % 3 === 0) cls += " ov-mac-end";
        if (item.confirm) cls += " ov-mac-confirm";
        btn.className = cls;
        btn.innerHTML = "<span class='ov-mac-ico'>" + getMacroSvg(item) + "</span>"
          + "<span class='ov-mac-lbl'>" + escapeHtml(item.lbl) + "</span>";
        grid.appendChild(btn);
        bindTap(btn, function () { triggerMacroItem(item); });
      })(items[i], i);
    }
  }

  function renderMacrosDetail(pages) {
    var grid = byId("dt-macro-grid");
    var tabs = byId("dt-macro-tabs");
    if (!grid) return;
    if (!pages || pages.length === 0) {
      grid.innerHTML = "<div class='mx-empty'>No macros configured in config/macros.json</div>";
      setText("dt-macro-page", "Page 0 / 0");
      return;
    }

    if (macroPage >= pages.length) macroPage = pages.length - 1;
    if (macroPage < 0) macroPage = 0;

    if (tabs) {
      tabs.innerHTML = "";
      for (var t = 0; t < pages.length; t++) {
        (function (pIdx, pName) {
          var tb = document.createElement("button");
          tb.type = "button";
          tb.className = (pIdx === macroPage) ? "macro-tab macro-tab-active" : "macro-tab";
          tb.textContent = pName;
          tabs.appendChild(tb);
          bindTap(tb, function () {
            macroPage = pIdx;
            renderMacrosDetail(pages);
          });
        })(t, pages[t].name || ("Page " + (t + 1)));
      }
    }

    var p = pages[macroPage];
    setText("dt-macro-page", "Page " + (macroPage + 1) + " / " + pages.length + " \u00b7 " + (p.name || ""));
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
        var cls = "btn-ctl mac-pad";
        if ((idx + 1) % 3 === 0) cls += " mac-pad-end";
        if (item.confirm) cls += " mac-pad-confirm";
        btn.className = cls;
        btn.innerHTML = "<span class='mac-pad-ico'>" + getMacroSvg(item) + "</span>"
          + "<span class='mac-pad-lbl'>" + escapeHtml(item.lbl) + "</span>"
          + "<span class='mac-pad-sub'>" + (item.confirm ? "Confirmation required" : "Tap to run") + "</span>";
        grid.appendChild(btn);
        bindTap(btn, function () { triggerMacroItem(item); });
      })(items[i], i);
    }
  }

  // ================= TABLET BATTERY & PHYSICAL BACKLIGHT BRIDGE =================
  function hasDevicePowerBridge() {
    return !!(window.CardDeckDevice && typeof window.CardDeckDevice.getPowerStatus === "function");
  }

  function applyTabletSleepDim(isDimmed) {
    if (!hasDevicePowerBridge() || typeof window.CardDeckDevice.setSleepDim !== "function") return;
    if (lastSleepDim === isDimmed) return;
    lastSleepDim = isDimmed;
    try {
      window.CardDeckDevice.setSleepDim(!!isDimmed);
    } catch (e) {}
  }

  function setTabletBrightness(pct) {
    var clamped = pct < 5 ? 5 : (pct > 100 ? 100 : Math.round(pct));
    tabletBrightness = clamped;
    if (hasDevicePowerBridge() && typeof window.CardDeckDevice.setBrightness === "function") {
      try {
        tabletBrightness = window.CardDeckDevice.setBrightness(clamped);
      } catch (e) {}
    }
    pollTabletPower();
    showToast("Brightness " + tabletBrightness + "%", false);
  }

  function pollTabletPower() {
    if (!hasDevicePowerBridge()) {
      setHidden("btn-power", true);
      return;
    }
    var p = null;
    try {
      p = JSON.parse(window.CardDeckDevice.getPowerStatus());
    } catch (e) {
      return;
    }
    if (!p) return;

    setHidden("btn-power", false);
    var lvl = typeof p.level === "number" ? p.level : -1;
    var chg = !!p.charging;
    var src = p.source || "BAT";
    var bri = typeof p.brightness === "number" ? p.brightness : tabletBrightness;
    tabletBrightness = bri;

    var chgMark = chg ? "\u26a1" : "";
    var batLabel = (lvl >= 0 ? (lvl + "%") : "--%") + (chgMark ? (" " + chgMark) : "");
    setText("bat-txt", batLabel);
    setText("bri-txt", "\u2600 " + bri + "%");

    var fillEl = byId("bat-fill");
    if (fillEl && lvl >= 0) {
      fillEl.style.width = Math.max(4, Math.min(100, lvl)) + "%";
      fillEl.className = (lvl <= 15) ? "bat-fill bat-fill-crit"
        : ((lvl <= 30 || (src === "USB" && lvl < 50)) ? "bat-fill bat-fill-warn" : "bat-fill");
    }

    var pillCls = "pill-btn pill-power";
    if (lvl >= 0 && lvl <= 15 && src !== "AC") {
      pillCls = "pill-btn pill-power pill-power-crit";
    } else if (lvl >= 0 && (lvl <= 30 || (src === "USB" && lvl < 50))) {
      pillCls = "pill-btn pill-power pill-power-warn";
    }
    setClass("btn-power", pillCls);

    // Update Power & Brightness modal fields
    var srcLabel = (src === "AC") ? "AC Fast Charger" : (src === "USB" ? "USB Port (Slow)" : "On Battery");
    setText("pwr-bat-hero", (lvl >= 0 ? (lvl + "%") : "--%") + " \u00b7 " + srcLabel);
    var mvTxt = (p.mv && p.mv > 0) ? ((p.mv / 1000.0).toFixed(2) + " V") : "--";
    var tmpTxt = (typeof p.temp_c === "number" && p.temp_c > 0) ? (p.temp_c.toFixed(1) + "\u00b0C") : "--";
    setText("pwr-bat-meta", "Voltage: " + mvTxt + "  \u00b7  Temp: " + tmpTxt);
    setText("pwr-bri-val", bri + "%");
    setBar("pwr-bri-fill", bri, "bar-accent");
  }

  // ================= MAIN STATE & TELEMETRY RENDERERS =================
  function setArtworkRev(artRev) {
    if (artRev === lastArtworkRev) return;
    lastArtworkRev = artRev;
    var ovImg = byId("ov-art-img");
    var dtImg = byId("dt-art-img");
    if (artRev > 0) {
      var url = "/api/artwork?rev=" + artRev;
      if (ovImg) ovImg.src = url;
      if (dtImg) dtImg.src = url;
      setHidden("ov-art-img", false);
      setHidden("ov-art-fallback", true);
      setHidden("dt-art-img", false);
      setHidden("dt-art-fallback", true);
    } else {
      setHidden("ov-art-img", true);
      setHidden("ov-art-fallback", false);
      setHidden("dt-art-img", true);
      setHidden("dt-art-fallback", false);
      if (ovImg) ovImg.src = "";
      if (dtImg) dtImg.src = "";
    }
  }

  function renderState(data) {
    if (!data) return;
    if (data.clock) syncClockFromServer(data.clock);

    var disp = data.display || {};
    var dev = data.device || {};
    var mb = data.mouse_bridge || {};
    var audio = data.audio || {};
    var media = data.media || {};
    var ack = data.last_ack || {};

    if (typeof disp.vol_step === "number" && disp.vol_step >= 1 && disp.vol_step <= 20) {
      volStep = disp.vol_step;
    }

    applyAppearance(disp.theme || currentTheme, disp.accent || currentAccent);
    setHidden("overlay-blackout", !disp.blackout);
    applyTabletSleepDim(!!disp.blackout);

    // Mouse Bridge status pill in header
    if (mb.enabled && mb.connected) {
      setHidden("pill-mouse", false);
      setText("pill-mouse-txt", mb.captured ? "MOUSE ACTIVE" : "MOUSE READY");
      setClass("pill-mouse", mb.captured ? "status-pill pill-warn" : "status-pill");
    } else {
      setHidden("pill-mouse", true);
    }

    // Optional Cardputer pill (hidden when absent)
    if (dev.connected) {
      setHidden("pill-cp", false);
      setText("pill-cp-txt", "CP:" + (dev.transport || "ON"));
    } else {
      setHidden("pill-cp", true);
    }

    // Optional FOLLOW mode when Cardputer is connected
    if (dev.connected && disp.view_mode === "FOLLOW" && disp.active_screen) {
      if (disp.active_screen !== lastCardputerMode) {
        lastCardputerMode = disp.active_screen;
        if (activeView !== disp.active_screen) setActiveView(disp.active_screen);
      }
    } else {
      lastCardputerMode = "";
    }

    // Media metadata
    var st = media.st || "NONE";
    var isPlay = (st === "PLAY");
    var stateTxt = isPlay ? "PLAYING" : (st === "PAUSE" ? "PAUSED" : (st === "STOP" ? "STOPPED" : "IDLE"));
    var title = media.title || "Nothing Playing";
    var artist = media.artist || (st === "NONE" ? "Waiting for active media session" : "");
    var album = media.album || "";
    var appName = media.app || "Idle";

    setText("ov-media-app", appName);
    setText("ov-media-state", stateTxt);
    setText("ov-media-title", title);
    setText("ov-media-artist", artist);
    setHidden("ov-media-album", !album);
    setText("ov-media-album", album);

    setText("dt-media-app", appName);
    setText("dt-media-state", stateTxt);
    setText("dt-media-title", title);
    setText("dt-media-artist", artist);
    setHidden("dt-media-album", !album);
    setText("dt-media-album", album);

    var ovPlayIco = byId("ov-play-ico");
    var dtPlayIco = byId("dt-play-ico");
    var wantIco = isPlay ? ICO_PAUSE : ICO_PLAY;
    if (ovPlayIco && ovPlayIco.innerHTML !== wantIco) ovPlayIco.innerHTML = wantIco;
    if (dtPlayIco && dtPlayIco.innerHTML !== wantIco) dtPlayIco.innerHTML = wantIco;
    setText("ov-play-lbl", isPlay ? "Pause" : "Play");
    setText("dt-play-lbl", isPlay ? "Pause" : "Play");

    // Artwork
    setArtworkRev(typeof media.art_rev === "number" ? media.art_rev : 0);

    // Timeline snapshot -> local 1s interpolation
    tlValid = !!media.timeline_valid && typeof media.dur === "number" && media.dur > 1;
    tlCanSeek = !!media.can_seek && tlValid;
    tlPlaying = isPlay;
    tlDur = tlValid ? media.dur : -1;
    tlAnchorPos = tlValid && typeof media.pos === "number" ? media.pos : -1;
    tlAnchorServerMs = typeof media.tl_ts === "number" && media.tl_ts > 0 ? media.tl_ts : getSyncedServerMs();
    tlRate = (typeof media.rate === "number" && media.rate > 0) ? media.rate : 1.0;
    renderTimelineTick();

    // Master Volume
    var mVol = typeof audio.master_vol === "number" ? audio.master_vol : -1;
    var mMute = !!audio.master_mute;
    var mTxt = mVol < 0 ? "N/A" : (mMute ? "MUTE" : (mVol + "%"));

    setBar("ov-master-fill", mVol, mMute ? "bar-muted" : "bar-accent");
    setText("ov-master-val", mTxt);
    setText("ov-mute-lbl", mMute ? "Unmute" : "Mute");
    setClass("ov-btn-mute", mMute ? "btn-ctl ov-t-btn ov-t-last btn-muted" : "btn-ctl ov-t-btn ov-t-last");

    setBar("dt-master-fill", mVol, mMute ? "bar-muted" : "bar-accent");
    setText("dt-master-val", mTxt);
    setText("btn-vol-down", "-" + volStep + "%");
    setText("btn-vol-up", "+" + volStep + "%");
    setText("btn-vol-mute", mMute ? "Unmute" : "Mute");
    setClass("btn-vol-mute", mMute ? "btn-ctl dock-vbtn btn-muted" : "btn-ctl dock-vbtn");

    // Mixer apps
    var apps = audio.apps || [];
    setText("ov-mixer-count", apps.length + (apps.length === 1 ? " app" : " apps"));
    if (activeView === "OVERVIEW") {
      renderMixerOverview(apps);
    } else if (activeView === "MIXER") {
      renderMixerDetail(audio);
    }

    // Macro Ack chip
    var ackTxt = ack.msg ? ack.msg : "Ready";
    setText("ov-macro-ack", ackTxt);
    setText("dt-macro-ack", ackTxt);
    var ackCls = (ack.msg && !ack.ok) ? "chip chip-warn" : "chip";
    setClass("ov-macro-ack", ackCls);
    setClass("dt-macro-ack", ackCls);
  }

  function renderProcs(list) {
    var el = byId("dt-procs-list");
    if (!el) return;
    if (!list || list.length === 0) {
      el.innerHTML = "<div class='proc-row'><span class='proc-name'>No data</span></div>";
      return;
    }
    var n = list.length > 8 ? 8 : list.length;
    var html = "";
    for (var i = 0; i < n; i++) {
      var p = list[i];
      var cls = (i === 0) ? "proc-row proc-row-top" : "proc-row";
      html += "<div class='" + cls + "'>"
        + "<span class='proc-name'>" + escapeHtml(p.n || "?") + "</span>"
        + "<span class='proc-stat'>" + p.c + "% &nbsp;/&nbsp; " + p.m + " MB</span>"
        + "</div>";
    }
    el.innerHTML = html;
  }

  function renderTelemetry(data) {
    if (!data || !data.sys) return;
    var s = data.sys;
    if (!s.valid) return;

    var upTxt = formatUptime(s.up);
    setText("ov-sys-up", upTxt);
    setText("dt-sys-up", upTxt);

    var cpuStr = s.cpu >= 0 ? (s.cpu + "%") : "N/A";
    var gpuStr = s.gpu >= 0 ? (s.gpu + "%") : "N/A";
    var gpuSub = s.gtemp >= 0 ? (s.gtemp + "\u00b0C") : "N/A";
    var ramStr = s.ram >= 0 ? (s.ram + "%") : "N/A";
    var ramSub = s.ram >= 0 ? (s.ram_u.toFixed(1) + "/" + Math.round(s.ram_t) + "G") : "";
    var dskStr = s.disk_p >= 0 ? (s.disk_p + "%") : "N/A";
    var dskSub = s.disk_f >= 0 ? (s.disk_f + "G free") : "";

    setText("ov-cpu-val", cpuStr);
    setText("ov-cpu-sub", s.ctemp >= 0 ? (s.ctemp + "\u00b0C") : "");
    setBar("ov-cpu-fill", s.cpu, heatColor(s.cpu));

    setText("ov-gpu-val", gpuStr);
    setText("ov-gpu-sub", gpuSub);
    setBar("ov-gpu-fill", s.gpu, heatColor(s.gpu));

    setText("ov-ram-val", ramStr);
    setText("ov-ram-sub", ramSub);
    setBar("ov-ram-fill", s.ram, heatColor(s.ram));

    setText("ov-dsk-val", dskStr);
    setText("ov-dsk-sub", dskSub);
    setBar("ov-dsk-fill", s.disk_p, heatColor(s.disk_p));

    var netTxt = "\u2193 " + formatRate(s.rx) + "  \u2191 " + formatRate(s.tx);
    var tmpTxt = "CPU " + (s.ctemp >= 0 ? (s.ctemp + "\u00b0C") : "N/A")
      + " \u00b7 GPU " + (s.gtemp >= 0 ? (s.gtemp + "\u00b0C") : "N/A");
    setText("ov-net-text", "NET " + netTxt);
    setText("ov-tmp-text", tmpTxt);

    if (activeView === "SYSTEM") {
      setText("dt-cpu-val", cpuStr + (s.ctemp >= 0 ? (" \u00b7 " + s.ctemp + "\u00b0C") : ""));
      setBar("dt-cpu-fill", s.cpu, heatColor(s.cpu));
      setText("dt-gpu-val", gpuStr + (s.gtemp >= 0 ? (" \u00b7 " + s.gtemp + "\u00b0C") : ""));
      setBar("dt-gpu-fill", s.gpu, heatColor(s.gpu));
      setText("dt-ram-val", ramStr + (ramSub ? (" \u00b7 " + ramSub) : ""));
      setBar("dt-ram-fill", s.ram, heatColor(s.ram));
      setText("dt-dsk-val", dskStr + (dskSub ? (" \u00b7 " + dskSub) : ""));
      setBar("dt-dsk-fill", s.disk_p, heatColor(s.disk_p));
      setText("dt-net-text", netTxt);
      setText("dt-tmp-text", tmpTxt);
      renderProcs(s.top || []);
    }
  }

  function renderStatic(data) {
    if (!data) return;
    var pages = (data.macros && data.macros.pages) ? data.macros.pages : [];
    renderMacrosOverview(pages);
    renderMacrosDetail(pages);

    var srv = data.server || {};
    var ipStr = (srv.ips && srv.ips.length > 0) ? srv.ips[0] : window.location.hostname;
    setText("dt-sys-host", "Host: " + (srv.host || "Local") + " (" + ipStr + ":" + (srv.port || 47321) + ") \u00b7 " + (srv.os || "").toUpperCase() + " \u00b7 v" + (srv.version || "0.7"));
  }

  // ================= POLLING & RECOVERY =================
  function markServerOk() {
    failCount = 0;
    lastOkMs = (new Date()).getTime();
    setHidden("overlay-offline", true);
    setText("pill-live-txt", "LIVE");
    setClass("pill-live", "status-pill pill-ok");
  }

  function markServerFail(reason) {
    failCount += 1;
    var idx = failCount - 1;
    if (idx >= BACKOFF_STEPS_MS.length) idx = BACKOFF_STEPS_MS.length - 1;
    var delayMs = BACKOFF_STEPS_MS[idx];

    setText("pill-live-txt", "OFFLINE");
    setClass("pill-live", "status-pill pill-err");

    if (failCount >= 3) {
      setText("offline-reason", "Link interrupted (" + reason + ") \u2014 automatic recovery active");
      setText("offline-retry", "Retrying in " + Math.round(delayMs / 1000) + "s (attempt #" + failCount + ")");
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

      if (data.clock) syncClockFromServer(data.clock);

      var nowMs = (new Date()).getTime();
      var macrosRev = data.macros_rev || 0;
      var refreshSeq = (data.display && data.display.refresh_seq) || 0;

      if (latestStatic === null || macrosRev !== lastMacrosRev || refreshSeq !== lastRefreshSeq) {
        lastRefreshSeq = refreshSeq;
        pollStatic();
      }

      if (nowMs >= lastTouchFeedbackUntil) {
        var mbChanged = latestState && latestState.mouse_bridge && data.mouse_bridge
          && (latestState.mouse_bridge.captured !== data.mouse_bridge.captured
              || latestState.mouse_bridge.connected !== data.mouse_bridge.connected);
        if (data.rev !== lastStateRev || latestState === null || mbChanged) {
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
      if (age >= STALE_AFTER_MS && failCount < 3) {
        setText("pill-live-txt", "STALE");
        setClass("pill-live", "status-pill pill-warn");
      }
    }
  }

  // ================= WIRE CONTROLS =================
  function wireControls() {
    initMixerSlots();

    // Artwork error fallback (never display broken image icon)
    var ovImg = byId("ov-art-img");
    var dtImg = byId("dt-art-img");
    if (ovImg) {
      ovImg.onerror = function () {
        setHidden("ov-art-img", true);
        setHidden("ov-art-fallback", false);
      };
    }
    if (dtImg) {
      dtImg.onerror = function () {
        setHidden("dt-art-img", true);
        setHidden("dt-art-fallback", false);
      };
    }

    // Bento cards -> expanded fullscreen views
    bindTap(byId("card-media"), function () { setActiveView("MEDIA"); });
    bindTap(byId("card-mixer"), function () { setActiveView("MIXER"); });
    bindTap(byId("card-system"), function () { setActiveView("SYSTEM"); });
    bindTap(byId("card-macros-hdr"), function () { setActiveView("MACROS"); });

    // Top bar controls
    bindTap(byId("btn-back-overview"), function () {
      setActiveView("OVERVIEW");
      if (latestState && latestState.display && latestState.display.view_mode === "FOLLOW") {
        postCommand({ action: "display_cmd", cmd: "overview" }, null, null);
      }
    });
    bindTap(byId("btn-accent"), function () {
      var order = ["amber", "mint", "red", "blue"];
      var idx = 0;
      for (var i = 0; i < order.length; i++) {
        if (order[i] === currentAccent) { idx = i; break; }
      }
      var nextAcc = order[(idx + 1) % order.length];
      applyAppearance(currentTheme, nextAcc);
      postCommand({ action: "display_cmd", cmd: "set_accent", value: nextAcc }, "Accent: " + nextAcc.toUpperCase(), null);
    });
    bindTap(byId("btn-theme"), function () {
      var nextTheme = (currentTheme === "dark") ? "light" : (currentTheme === "light" ? "retro" : "dark");
      applyAppearance(nextTheme, currentAccent);
      postCommand({ action: "display_cmd", cmd: "set_theme", value: nextTheme }, "Theme: " + nextTheme.toUpperCase(), null);
    });
    bindTap(byId("btn-blackout"), function () {
      setHidden("overlay-blackout", false);
      applyTabletSleepDim(true);
      postCommand({ action: "display_cmd", cmd: "set_blackout", value: "true" }, null, null);
    });
    bindTap(byId("btn-refresh"), function () {
      lastStateRev = -1;
      lastSysRev = -1;
      lastArtworkRev = -1;
      pollStatic();
      postCommand({ action: "display_cmd", cmd: "refresh" }, "Syncing...", null);
    });

    bindTap(byId("overlay-blackout"), function () {
      setHidden("overlay-blackout", true);
      applyTabletSleepDim(false);
      if (latestState && latestState.display) latestState.display.blackout = false;
      postCommand({ action: "display_cmd", cmd: "set_blackout", value: "false" }, null, null);
    });

    // Tablet Power & Backlight Brightness modal
    bindTap(byId("btn-power"), function () {
      pollTabletPower();
      setHidden("modal-power", false);
    });
    bindTap(byId("btn-pwr-close"), function () { setHidden("modal-power", true); });
    bindTap(byId("btn-bri-10"), function () { setTabletBrightness(10); });
    bindTap(byId("btn-bri-25"), function () { setTabletBrightness(25); });
    bindTap(byId("btn-bri-40"), function () { setTabletBrightness(40); });
    bindTap(byId("btn-bri-70"), function () { setTabletBrightness(70); });
    bindTap(byId("btn-bri-100"), function () { setTabletBrightness(100); });
    bindTap(byId("btn-bri-dn"), function () { setTabletBrightness(tabletBrightness - 10); });
    bindTap(byId("btn-bri-up"), function () { setTabletBrightness(tabletBrightness + 10); });

    // Overview inline Media & Volume controls (stopPropagation prevents opening detail view)
    bindTap(byId("ov-btn-prev"), function () { postCommand({ action: "media_prev" }, "Previous", null); });
    bindTap(byId("ov-btn-play"), function () { postCommand({ action: "media_play_pause" }, "Play / Pause", null); });
    bindTap(byId("ov-btn-next"), function () { postCommand({ action: "media_next" }, "Next", null); });
    bindTap(byId("ov-btn-mute"), function () {
      optimisticMasterMute();
      postCommand({ action: "master_mute" }, null, null);
    });
    bindTap(byId("ov-btn-vdn"), function () {
      optimisticMasterVol(-volStep);
      postCommand({ action: "master_vol", delta: -volStep }, null, null);
    });
    bindTap(byId("ov-btn-vup"), function () {
      optimisticMasterVol(volStep);
      postCommand({ action: "master_vol", delta: volStep }, null, null);
    });

    // Detail Media controls + click-to-seek
    bindTap(byId("btn-media-prev"), function () { postCommand({ action: "media_prev" }, "Previous", null); });
    bindTap(byId("btn-media-play"), function () { postCommand({ action: "media_play_pause" }, "Play / Pause", null); });
    bindTap(byId("btn-media-next"), function () { postCommand({ action: "media_next" }, "Next", null); });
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

    var seekEl = byId("dt-seek-hit");
    if (seekEl) {
      seekEl.addEventListener("click", function (ev) {
        if (!tlCanSeek || !tlValid || tlDur <= 0) return;
        var rect = seekEl.getBoundingClientRect();
        if (!rect || rect.width <= 0) return;
        var clickX = (ev && typeof ev.clientX === "number") ? (ev.clientX - rect.left) : 0;
        var ratio = clickX / rect.width;
        if (ratio < 0) ratio = 0;
        if (ratio > 1) ratio = 1;
        var targetSec = Math.round(ratio * tlDur);
        tlAnchorPos = targetSec;
        tlAnchorServerMs = getSyncedServerMs();
        renderTimelineTick();
        postCommand({ action: "media_seek", pos: targetSec }, "Seek " + formatMmSs(targetSec), null);
      }, false);
    }

    // Detail Mixer Master & Pagination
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

    // Detail Macros pagination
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

    // Confirm modal
    bindTap(byId("btn-confirm-cancel"), function () { closeConfirmModal(); });
    bindTap(byId("btn-confirm-ok"), function () {
      var item = pendingConfirmMacro;
      closeConfirmModal();
      if (item) {
        postCommand({ action: "macro_run", id: item.id, confirmed: true }, item.lbl, null);
      }
    });
  }

  wireControls();
  renderClock();
  pollTabletPower();
  window.setInterval(function () {
    renderClock();
    renderTimelineTick();
    checkStale();
  }, 1000);
  window.setInterval(pollTabletPower, 10000);

  pollStatic();
  pollState();
  window.setTimeout(pollTelemetry, 300);
})();
