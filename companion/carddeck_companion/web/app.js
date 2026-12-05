/* CardDeck Remote Display — Strict ES5 Legacy Android Client
 * Uses XMLHttpRequest only (no Fetch, no Promises, no let/const/arrows).
 * Prevents concurrent polling, uses progressive backoff, and only mutates changed DOM nodes.
 */
(function () {
  "use strict";

  var STATE_POLL_MS = 750;
  var SYS_POLL_MS = 2500;
  var XHR_TIMEOUT_MS = 2500;
  var STALE_AFTER_MS = 4500;
  var BACKOFF_STEPS_MS = [1000, 2000, 4000, 8000, 10000];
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

  var latestState = null;
  var latestSys = null;
  var latestStatic = null;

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
    if (!el) {
      return;
    }
    var hasHidden = el.className.indexOf("hidden") !== -1;
    if (hide && !hasHidden) {
      el.className = el.className ? (el.className + " hidden") : "hidden";
    } else if (!hide && hasHidden) {
      el.className = el.className.replace(/\bhidden\b/g, "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
    }
  }

  function initBar(id, count) {
    var el = byId(id);
    if (!el) {
      return;
    }
    var html = [];
    for (var i = 0; i < count; i++) {
      html.push('<span class="seg"></span>');
    }
    el.innerHTML = html.join("");
    barCache[id] = { count: count, lit: -1, tone: "" };
  }

  function updateBar(id, pct, toneOverride) {
    var meta = barCache[id];
    if (!meta) {
      return;
    }
    var lit = 0;
    var tone = "seg-green";
    if (typeof pct === "number" && pct >= 0) {
      lit = Math.round((pct * meta.count) / 100);
      if (lit > meta.count) lit = meta.count;
      if (lit < 0) lit = 0;
      if (toneOverride) {
        tone = toneOverride;
      } else if (pct >= 90) {
        tone = "seg-red";
      } else if (pct >= 75) {
        tone = "seg-amber";
      }
    } else {
      lit = 0;
      tone = "seg-green";
    }

    if (meta.lit === lit && meta.tone === tone) {
      return;
    }
    var el = byId(id);
    if (!el) {
      return;
    }
    var nodes = el.childNodes;
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].className = (i < lit) ? ("seg " + tone) : "seg";
    }
    meta.lit = lit;
    meta.tone = tone;
  }

  function buildInlineBarHtml(count, pct, tone) {
    var lit = 0;
    if (typeof pct === "number" && pct >= 0) {
      lit = Math.round((pct * count) / 100);
      if (lit > count) lit = count;
    }
    var out = ['<span class="seg-bar">'];
    for (var i = 0; i < count; i++) {
      out.push(i < lit ? ('<span class="seg ' + tone + '"></span>') : '<span class="seg"></span>');
    }
    out.push("</span>");
    return out.join("");
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatNet(kbps) {
    if (typeof kbps !== "number" || kbps < 0) {
      return "N/A";
    }
    if (kbps >= 1024) {
      return (kbps / 1024).toFixed(1) + "M";
    }
    return kbps + "K";
  }

  function formatUptime(sec) {
    if (typeof sec !== "number" || sec < 0) {
      return "--";
    }
    var hrs = Math.floor(sec / 3600);
    var mins = Math.floor((sec % 3600) / 60);
    return hrs + "h" + (mins < 10 ? "0" + mins : mins) + "m";
  }

  function updateClock() {
    var d = new Date();
    var hh = d.getHours();
    var mm = d.getMinutes();
    setText("clock-text", (hh < 10 ? "0" + hh : hh) + ":" + (mm < 10 ? "0" + mm : mm));

    if (lastOkMs > 0) {
      var age = (new Date().getTime()) - lastOkMs;
      setHidden("badge-stale", age < STALE_AFTER_MS || failCount > 0);
    }
  }

  function renderMixerList(targetId, audio, maxRows, barCount) {
    var el = byId(targetId);
    if (!el || !audio) {
      return;
    }
    var rows = [];
    // Master channel first in follow mixer
    if (targetId === "fl-mixer-list") {
      var mMute = !!audio.master_mute;
      var mVol = typeof audio.master_vol === "number" ? audio.master_vol : -1;
      rows.push(
        '<div class="mixer-row">' +
          '<span class="mx-name">MASTER</span>' +
          buildInlineBarHtml(barCount, mVol, mMute ? "seg-amber" : "seg-green") +
          '<span class="mx-val' + (mMute ? " val-amber" : "") + '">' +
            (mMute ? "MUT" : (mVol >= 0 ? (mVol + "%") : "--%")) +
          "</span>" +
        "</div>"
      );
    }

    var apps = audio.apps || [];
    if (apps.length === 0 && targetId === "ov-mixer-list") {
      rows.push('<div class="mixer-row"><span class="mx-name val-dim">NO ACTIVE AUDIO APPS</span></div>');
    } else {
      for (var i = 0; i < apps.length && i < maxRows; i++) {
        var a = apps[i];
        var mute = !!a.mute;
        var pinHtml = a.pin ? '<span class="mx-pin">*</span>' : "";
        rows.push(
          '<div class="mixer-row">' +
            '<span class="mx-name">' + pinHtml + escapeHtml(a.name) + "</span>" +
            buildInlineBarHtml(barCount, a.vol, mute ? "seg-amber" : "seg-mid") +
            '<span class="mx-val' + (mute ? " val-amber" : "") + '">' +
              (mute ? "MUT" : (a.vol + "%")) +
            "</span>" +
          "</div>"
        );
      }
    }

    var html = rows.join("");
    if (textCache[targetId] !== html) {
      el.innerHTML = html;
      textCache[targetId] = html;
    }
  }

  function renderMacros(staticData) {
    var pages = (staticData && staticData.macros && staticData.macros.pages) ? staticData.macros.pages : [];

    // Overview compact strip (Page 1)
    var stripEl = byId("ov-macro-strip");
    if (stripEl) {
      var chips = [];
      if (pages.length > 0 && pages[0].items) {
        var items = pages[0].items;
        for (var i = 0; i < items.length && i < 6; i++) {
          chips.push(
            '<div class="macro-chip"><span class="macro-key">[' +
              MACRO_KEYS[i] +
              "]</span>" +
              escapeHtml(items[i].lbl) +
              "</div>"
          );
        }
      } else {
        chips.push('<div class="val-dim">NO MACROS CONFIGURED</div>');
      }
      var stripHtml = chips.join("");
      if (textCache["ov-macro-strip"] !== stripHtml) {
        stripEl.innerHTML = stripHtml;
        textCache["ov-macro-strip"] = stripHtml;
      }
    }

    // Follow full pages
    var pagesEl = byId("fl-macros-pages");
    if (pagesEl) {
      var blocks = [];
      for (var p = 0; p < pages.length; p++) {
        var pg = pages[p];
        var cards = [];
        var pItems = pg.items || [];
        for (var j = 0; j < pItems.length && j < 6; j++) {
          cards.push(
            '<div class="fl-macro-card"><span class="macro-key">[' +
              MACRO_KEYS[j] +
              "]</span>" +
              escapeHtml(pItems[j].lbl) +
              "</div>"
          );
        }
        blocks.push(
          '<div class="fl-macro-page">' +
            '<div class="fl-macro-page-title">PAGE ' + (p + 1) + ": " + escapeHtml(pg.name) + "</div>" +
            cards.join("") +
            '<div class="clearfix"></div>' +
          "</div>"
        );
      }
      var pagesHtml = blocks.length ? blocks.join("") : '<div class="val-dim">NO MACROS CONFIGURED</div>';
      if (textCache["fl-macros-pages"] !== pagesHtml) {
        pagesEl.innerHTML = pagesHtml;
        textCache["fl-macros-pages"] = pagesHtml;
      }
    }
  }

  function renderState(data) {
    if (!data) {
      return;
    }
    latestState = data;

    var disp = data.display || {};
    var dev = data.device || {};
    var audio = data.audio || {};
    var media = data.media || {};
    var ack = data.last_ack || {};

    // Software blackout rest screen
    setHidden("overlay-blackout", !disp.blackout);

    // View mode (OVERVIEW vs FOLLOW)
    var isFollow = (disp.view_mode === "FOLLOW");
    var activeScreen = disp.active_screen || dev.mode || "MEDIA";

    setText("badge-view", isFollow ? "FOLLOW" : "OVERVIEW");
    setClass("badge-view", isFollow ? "badge badge-amber" : "badge badge-green");

    setText("badge-link", dev.connected ? ("CARDPUTER: " + dev.transport) : "CARDPUTER: OFFLINE");
    setClass("badge-link", dev.connected ? "badge badge-green" : "badge badge-amber");

    setText("badge-screen", activeScreen);

    setHidden("view-overview", isFollow);
    setHidden("view-follow", !isFollow);

    // Toggle secondary details in OVERVIEW (controlled via Cardputer Fn+I)
    var showDetails = (disp.show_details !== false);
    setHidden("ov-panel-macros", !showDetails);
    setHidden("ov-procs-wrap", !showDetails);
    setHidden("ov-panel-hermes", !showDetails);

    // Follow active pane selection
    setHidden("fl-media", !(isFollow && activeScreen === "MEDIA"));
    setHidden("fl-mixer", !(isFollow && activeScreen === "MIXER"));
    setHidden("fl-macros", !(isFollow && activeScreen === "MACROS"));
    setHidden("fl-system", !(isFollow && activeScreen === "SYSTEM"));
    setHidden("fl-hermes", !(isFollow && activeScreen === "HERMES"));

    // Media info
    var st = media.st || "NONE";
    var isPlay = (st === "PLAY");
    var isPause = (st === "PAUSE");
    var icon = isPlay ? ">" : (isPause ? "||" : "--");
    var title = media.title ? media.title : "NO ACTIVE MEDIA SESSION";
    var artist = media.artist ? media.artist : (media.app ? ("SOURCE: " + media.app) : "STANDBY");
    var appTag = media.app ? media.app.toUpperCase() : "IDLE";

    setText("ov-media-app", appTag);
    setText("ov-media-icon", icon);
    setClass("ov-media-icon", isPause ? "play-icon play-icon-amber" : "play-icon");
    setText("ov-media-title", title);
    setText("ov-media-artist", artist);

    setText("fl-media-app", appTag);
    setText("fl-media-status", isPlay ? "> PLAYING" : (isPause ? "|| PAUSED" : "-- STOPPED"));
    setText("fl-media-title", title);
    setText("fl-media-artist", artist);

    // Master Volume
    var mVol = (typeof audio.master_vol === "number") ? audio.master_vol : -1;
    var mMute = !!audio.master_mute;
    var mText = mMute ? "MUTE" : (mVol >= 0 ? (mVol + "%") : "--%");
    var mTone = mMute ? "seg-amber" : "seg-green";

    updateBar("ov-master-bar", mVol, mTone);
    setText("ov-master-val", mText);
    setClass("ov-master-val", mMute ? "vol-val val-amber" : "vol-val");

    updateBar("fl-master-bar", mVol, mTone);
    setText("fl-master-val", mText);
    setClass("fl-master-val", mMute ? "vol-val vol-val-xl val-amber" : "vol-val vol-val-xl");

    // Mixer lists
    var appCount = (audio.apps && audio.apps.length) ? audio.apps.length : 0;
    setText("ov-mixer-count", appCount + " APPS");
    setText("fl-mixer-count", appCount + " APPS");
    renderMixerList("ov-mixer-list", audio, 5, 14);
    renderMixerList("fl-mixer-list", audio, 8, 22);

    // Macro ack
    if (ack && ack.msg) {
      var ackTxt = (ack.ok ? "OK: " : "ERR: ") + ack.msg;
      setText("ov-macro-ack", ackTxt);
      setText("fl-macro-ack", ackTxt);
    }

    // Trigger static macros fetch if changed or force-refreshed
    if (data.macros_rev !== lastMacrosRev || disp.refresh_seq !== lastRefreshSeq) {
      lastMacrosRev = data.macros_rev;
      lastRefreshSeq = disp.refresh_seq;
      fetchStatic();
    }
  }

  function renderProcs(targetId, top) {
    var el = byId(targetId);
    if (!el) {
      return;
    }
    var rows = [];
    if (!top || top.length === 0) {
      rows.push('<div class="proc-row val-dim">NO PROCESS DATA</div>');
    } else {
      for (var i = 0; i < top.length; i++) {
        var p = top[i];
        rows.push(
          '<div class="proc-row' + (i === 0 ? " proc-row-top" : "") + '">' +
            '<span class="proc-name">' + escapeHtml(p.n) + "</span>" +
            '<span class="proc-stat">' + p.c + "% / " + p.m + "M</span>" +
          "</div>"
        );
      }
    }
    var html = rows.join("");
    if (textCache[targetId] !== html) {
      el.innerHTML = html;
      textCache[targetId] = html;
    }
  }

  function renderTelemetry(data) {
    if (!data || !data.sys) {
      return;
    }
    latestSys = data;
    var s = data.sys;
    if (!s.valid) {
      return;
    }

    var upTxt = "UP " + formatUptime(s.up);
    setText("ov-sys-up", upTxt);
    setText("fl-sys-up", upTxt);

    var cpuTxt = (s.cpu >= 0) ? (s.cpu + "%" + (s.ctemp >= 0 ? (" " + s.ctemp + "C") : "")) : "N/A";
    var gpuTxt = (s.gpu >= 0) ? (s.gpu + "%" + (s.gtemp >= 0 ? (" " + s.gtemp + "C") : "")) : "N/A";
    var ramTxt = (s.ram >= 0) ? (s.ram + "% " + Math.round(s.ram_u) + "/" + Math.round(s.ram_t) + "G") : "N/A";
    var dskTxt = (s.disk_p >= 0) ? (s.disk_p + "% " + s.disk_f + "Gf") : "N/A";

    updateBar("ov-cpu-bar", s.cpu);
    updateBar("ov-gpu-bar", s.gpu);
    updateBar("ov-ram-bar", s.ram);
    updateBar("ov-dsk-bar", s.disk_p);

    updateBar("fl-cpu-bar", s.cpu);
    updateBar("fl-gpu-bar", s.gpu);
    updateBar("fl-ram-bar", s.ram);
    updateBar("fl-dsk-bar", s.disk_p);

    setText("ov-cpu-val", cpuTxt);
    setText("ov-gpu-val", gpuTxt);
    setText("ov-ram-val", ramTxt);
    setText("ov-dsk-val", dskTxt);

    setText("fl-cpu-val", cpuTxt);
    setText("fl-gpu-val", gpuTxt);
    setText("fl-ram-val", ramTxt);
    setText("fl-dsk-val", dskTxt);

    var netTxt = "NET D:" + formatNet(s.rx) + " U:" + formatNet(s.tx);
    var tmpTxt = "TMP C:" + (s.ctemp >= 0 ? (s.ctemp + "C") : "N/A") +
                 " G:" + (s.gtemp >= 0 ? (s.gtemp + "C") : "N/A");

    setText("ov-net-text", netTxt);
    setText("ov-tmp-text", tmpTxt);
    setText("fl-net-text", netTxt);
    setText("fl-tmp-text", tmpTxt);

    renderProcs("ov-procs-list", s.top);
    renderProcs("fl-procs-list", s.top);
  }

  function xhrGetJson(url, onSuccess, onError) {
    var xhr = new XMLHttpRequest();
    xhr.open("GET", url + "?_=" + (new Date().getTime()), true);
    xhr.timeout = XHR_TIMEOUT_MS;
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) {
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          var parsed = JSON.parse(xhr.responseText);
          onSuccess(parsed);
        } catch (e) {
          onError("INVALID JSON");
        }
      } else {
        onError(xhr.status ? ("HTTP " + xhr.status) : "UNREACHABLE");
      }
    };
    xhr.ontimeout = function () {
      onError("TIMEOUT");
    };
    try {
      xhr.send();
    } catch (e) {
      onError("NETWORK ERROR");
    }
  }

  function nextBackoffMs() {
    var idx = failCount - 1;
    if (idx < 0) idx = 0;
    if (idx >= BACKOFF_STEPS_MS.length) idx = BACKOFF_STEPS_MS.length - 1;
    return BACKOFF_STEPS_MS[idx];
  }

  function fetchStatic() {
    if (staticInFlight) {
      return;
    }
    staticInFlight = true;
    xhrGetJson(
      "/api/static",
      function (data) {
        staticInFlight = false;
        latestStatic = data;
        renderMacros(data);
        if (data.server) {
          var ip = (data.server.ips && data.server.ips.length) ? data.server.ips[0] : "";
          setText("footer-host", "HOST: " + data.server.host + (ip ? (" (" + ip + ":" + data.server.port + ")") : "") + " v" + data.server.version);
        }
      },
      function () {
        staticInFlight = false;
      }
    );
  }

  function pollState() {
    if (stateInFlight) {
      return;
    }
    stateInFlight = true;
    xhrGetJson(
      "/api/state",
      function (data) {
        stateInFlight = false;
        failCount = 0;
        lastOkMs = new Date().getTime();

        setHidden("overlay-offline", true);
        setHidden("badge-stale", true);
        setText("badge-server", "LIVE");
        setClass("badge-server", "badge badge-green");

        if (data.rev !== lastStateRev) {
          lastStateRev = data.rev;
          renderState(data);
        }
        window.setTimeout(pollState, STATE_POLL_MS);
      },
      function (reason) {
        stateInFlight = false;
        failCount++;
        var waitMs = nextBackoffMs();

        setText("badge-server", "OFFLINE");
        setClass("badge-server", "badge badge-red");
        if (failCount >= 2) {
          setHidden("overlay-offline", false);
          setText("offline-reason", "COMPANION UNREACHABLE (" + reason + ")");
          setText("offline-retry", "RETRYING IN " + Math.round(waitMs / 1000) + "s...");
        }
        window.setTimeout(pollState, waitMs);
      }
    );
  }

  function pollTelemetry() {
    if (sysInFlight) {
      window.setTimeout(pollTelemetry, SYS_POLL_MS);
      return;
    }
    if (failCount >= 2) {
      window.setTimeout(pollTelemetry, SYS_POLL_MS);
      return;
    }
    sysInFlight = true;
    xhrGetJson(
      "/api/telemetry",
      function (data) {
        sysInFlight = false;
        if (data.rev !== lastSysRev) {
          lastSysRev = data.rev;
          renderTelemetry(data);
        }
        window.setTimeout(pollTelemetry, SYS_POLL_MS);
      },
      function () {
        sysInFlight = false;
        window.setTimeout(pollTelemetry, SYS_POLL_MS);
      }
    );
  }

  function boot() {
    initBar("ov-master-bar", 20);
    initBar("fl-master-bar", 24);
    initBar("ov-cpu-bar", 14);
    initBar("ov-gpu-bar", 14);
    initBar("ov-ram-bar", 14);
    initBar("ov-dsk-bar", 14);
    initBar("fl-cpu-bar", 18);
    initBar("fl-gpu-bar", 18);
    initBar("fl-ram-bar", 18);
    initBar("fl-dsk-bar", 18);

    updateClock();
    window.setInterval(updateClock, 1000);

    fetchStatic();
    pollState();
    pollTelemetry();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
