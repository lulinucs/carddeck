/* CardDeck Pocket — Mobile-First Controller & Pocket Remote Client (zero external deps) */
(function () {
  "use strict";

  const bridge = window.CardDeckPocket || null;

  const state = {
    tab: "overview",
    active: true,
    connected: false,
    authenticated: false,
    deviceId: "",
    remoteAllowed: false,
    remoteState: "OFFLINE",
    remoteDetail: "",
    macroPageIdx: 0,
    macrosPages: [],
    lastMacrosRev: -1,
    lastArtRev: -1,
    clockOffsetMs: 0,
    clockUtcOffsetMin: null,
    media: null,
    audio: null,
    sys: null,
    prefs: {
      theme: "dark",
      accent: "amber",
      sensitivity: 1.4,
      natural_scroll: true
    },
    activeSliderKey: null,
    pendingConfirm: null,
    dragLocked: false,
    activeMods: { ctrl: false, alt: false, shift: false }
  };

  const SENS_STEPS = [0.8, 1.1, 1.4, 1.8, 2.3, 2.8];

  const $ = (id) => document.getElementById(id);

  function fmtTime(sec) {
    if (sec == null || sec < 0 || !isFinite(sec)) return "--:--";
    const s = Math.floor(sec);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const mm = (m < 10 ? "0" : "") + m;
    const rr = (r < 10 ? "0" : "") + r;
    return h > 0 ? h + ":" + mm + ":" + rr : mm + ":" + rr;
  }

  function fmtRate(kbps) {
    if (kbps == null || kbps < 0) return "--";
    if (kbps >= 1024) return (kbps / 1024).toFixed(1) + " MB/s";
    return Math.round(kbps) + " KB/s";
  }

  function fmtUptime(sec) {
    if (!sec || sec <= 0) return "--";
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    if (d > 0) return d + "d " + h + "h";
    if (h > 0) return h + "h " + m + "m";
    return m + "m";
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 1800);
  }

  function applyThemeLocal(theme, accent) {
    if (theme) state.prefs.theme = theme;
    if (accent) state.prefs.accent = accent;
    document.body.className = "theme-" + state.prefs.theme + " accent-" + state.prefs.accent;
    try {
      localStorage.setItem("cd_pocket_theme", state.prefs.theme);
      localStorage.setItem("cd_pocket_accent", state.prefs.accent);
      localStorage.setItem("cd_pocket_sens", String(state.prefs.sensitivity));
    } catch (_) {}
    document.querySelectorAll("#set-theme-row .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.theme === state.prefs.theme);
    });
    document.querySelectorAll("#set-accent-row .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.accent === state.prefs.accent);
    });
    const sensBtn = $("btn-rem-sens");
    if (sensBtn) sensBtn.textContent = state.prefs.sensitivity.toFixed(1) + "x";
  }

  async function apiGet(path) {
    const res = await fetch(path, { cache: "no-store", credentials: "same-origin" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return res.json();
  }

  async function apiPost(path, payload) {
    const res = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CardDeck-Requested-With": "CardDeckUI"
      },
      body: JSON.stringify(payload || {})
    });
    const data = await res.json().catch(() => ({ ok: false, msg: "HTTP " + res.status }));
    return { status: res.status, data };
  }

  async function sendCmd(action, extra) {
    const body = Object.assign({ action: action }, extra || {});
    try {
      const { status, data } = await apiPost("/api/cmd", body);
      if (status === 401) {
        state.authenticated = false;
        updateAuthUi();
        showToast("Pareamento necessário");
        return null;
      }
      if (!data.ok && data.msg) {
        showToast(data.msg);
      } else if (action === "macro_run" && data.msg) {
        showToast(data.msg);
      }
      if (data.state) {
        applyStatePayload(data.state);
      }
      return data;
    } catch (_) {
      showToast("Companion offline");
      return null;
    }
  }

  function savePrefsToServer(patch) {
    if (!state.authenticated) return;
    apiPost("/api/devices/prefs", patch).catch(() => {});
  }

  // Coalesced slider sender (prevents flooding backend while dragging)
  const sliderSched = {};
  function sendSliderCoalesced(key, action, payload, immediate) {
    const slot = sliderSched[key] || { timer: null, lastSent: 0, pending: null };
    sliderSched[key] = slot;
    slot.pending = { action, payload };

    const flush = () => {
      slot.timer = null;
      if (!slot.pending) return;
      const p = slot.pending;
      slot.pending = null;
      slot.lastSent = Date.now();
      sendCmd(p.action, p.payload);
    };

    if (immediate) {
      if (slot.timer) clearTimeout(slot.timer);
      flush();
      return;
    }
    const elapsed = Date.now() - slot.lastSent;
    if (elapsed >= 110) {
      if (slot.timer) clearTimeout(slot.timer);
      flush();
    } else if (!slot.timer) {
      slot.timer = setTimeout(flush, 110 - elapsed);
    }
  }

  // Clock synchronized with host PC companion
  function renderClock() {
    const el = $("hdr-clock");
    if (!el) return;
    const nowMs = Date.now() + state.clockOffsetMs;
    if (state.clockUtcOffsetMin !== null) {
      const d = new Date(nowMs + state.clockUtcOffsetMin * 60000);
      const hh = String(d.getUTCHours()).padStart(2, "0");
      const mm = String(d.getUTCMinutes()).padStart(2, "0");
      el.textContent = hh + ":" + mm;
    } else {
      const d = new Date(nowMs);
      const hh = String(d.getHours()).padStart(2, "0");
      const mm = String(d.getMinutes()).padStart(2, "0");
      el.textContent = hh + ":" + mm;
    }
  }

  // Live interpolated media timeline
  function computeLivePosition() {
    const m = state.media;
    if (!m || !m.timeline_valid || m.dur <= 0) return { pos: -1, dur: -1, pct: 0 };
    let pos = Number(m.pos || 0);
    if (m.st === "PLAY" && m.tl_ts > 0) {
      const serverNow = Date.now() + state.clockOffsetMs;
      const elapsedSec = Math.max(0, (serverNow - m.tl_ts) / 1000.0);
      const rate = (m.rate && m.rate > 0) ? m.rate : 1.0;
      pos = Math.min(m.dur, pos + elapsedSec * rate);
    }
    pos = Math.max(0, Math.min(m.dur, pos));
    return { pos, dur: m.dur, pct: (pos / m.dur) * 100.0 };
  }

  function renderTimelineTick() {
    const t = computeLivePosition();
    const curStr = fmtTime(t.pos);
    const durStr = fmtTime(t.dur);
    $("ov-prog-fill").style.width = t.pct.toFixed(1) + "%";
    $("ov-time-cur").textContent = curStr;
    $("ov-time-dur").textContent = durStr;
    $("med-seek-fill").style.width = t.pct.toFixed(1) + "%";
    $("med-seek-thumb").style.left = t.pct.toFixed(1) + "%";
    $("med-time-cur").textContent = curStr;
    $("med-time-dur").textContent = durStr;
  }

  function updateAuthUi() {
    $("pair-banner").classList.toggle("hidden", state.authenticated);
    const pill = $("hdr-status");
    if (!state.connected) {
      pill.textContent = "OFFLINE";
      pill.className = "pill pill-err";
    } else if (!state.authenticated) {
      pill.textContent = "PAREAR";
      pill.className = "pill pill-warn";
    } else {
      pill.textContent = "LIVE";
      pill.className = "pill pill-ok";
    }
    updateRemoteUi();
  }

  function updateArt(artRev) {
    if (artRev === state.lastArtRev) return;
    state.lastArtRev = artRev;
    const imgs = [$("ov-art-img"), $("med-art-img")];
    const fallbacks = [$("ov-art-fallback"), $("med-art-fallback")];
    if (!artRev || artRev <= 0) {
      imgs.forEach((im) => { im.classList.add("hidden"); im.removeAttribute("src"); });
      fallbacks.forEach((fb) => fb.classList.remove("hidden"));
      return;
    }
    const url = "/api/artwork?rev=" + encodeURIComponent(artRev);
    imgs.forEach((im, idx) => {
      im.onload = () => {
        im.classList.remove("hidden");
        fallbacks[idx].classList.add("hidden");
      };
      im.onerror = () => {
        im.classList.add("hidden");
        fallbacks[idx].classList.remove("hidden");
      };
      im.src = url;
    });
  }

  function renderMedia(m) {
    state.media = m;
    const playing = m.st === "PLAY";
    const hasTrack = m.st !== "NONE" && (m.title || m.artist);
    const title = hasTrack ? (m.title || "Sem título") : "Nenhuma mídia ativa";
    const artist = hasTrack ? (m.artist || m.app || "") : "Reproduza algo no computador";
    const appLabel = (m.app || "MEDIA").toUpperCase();
    const stLabel = playing ? "PLAY" : (m.st === "PAUSE" ? "PAUSE" : "IDLE");

    $("ov-media-app").textContent = appLabel;
    $("ov-media-state").textContent = stLabel;
    $("ov-media-title").textContent = title;
    $("ov-media-artist").textContent = artist;

    $("med-app").textContent = appLabel;
    $("med-state").textContent = stLabel;
    $("med-title").textContent = title;
    $("med-artist").textContent = artist;
    $("med-album").textContent = m.album || "";
    $("med-seek-hint").textContent = (m.timeline_valid && m.can_seek) ? "toque para avançar" : "";

    const iconPath = playing
      ? '<rect x="6" y="5" width="4" height="14"></rect><rect x="14" y="5" width="4" height="14"></rect>'
      : '<path d="M8 5v14l11-7z"/>';
    $("ov-play-ico").innerHTML = iconPath;
    $("med-play-ico").innerHTML = iconPath;

    updateArt(m.art_rev || 0);
    renderTimelineTick();
  }

  function renderAudio(a) {
    state.audio = a;
    const vol = a.master_vol >= 0 ? a.master_vol : 0;
    const muted = !!a.master_mute;
    const label = a.master_vol < 0 ? "--%" : (muted ? "MUTE" : vol + "%");

    $("ov-vol-val").textContent = label;
    $("med-vol-val").textContent = label;
    $("mix-master-val").textContent = label;

    [$("ov-mute-btn"), $("med-mute-btn"), $("mix-master-mute")].forEach((b) => {
      b.classList.toggle("chip-muted-on", muted);
    });

    if (state.activeSliderKey !== "master") {
      $("ov-vol-slider").value = vol;
      $("med-vol-slider").value = vol;
      $("mix-master-slider").value = vol;
    }

    renderMixerApps(a.apps || []);
  }

  function renderMixerApps(apps) {
    const list = $("mix-apps-list");
    if (!list) return;
    if (!apps.length) {
      list.innerHTML = '<div class="card"><span class="mixer-sub">Nenhum aplicativo reproduzindo áudio agora.</span></div>';
      return;
    }

    // Reconcile without destroying active slider under finger
    const existing = {};
    list.querySelectorAll("[data-app-card]").forEach((el) => {
      existing[el.dataset.appCard] = el;
    });

    const seen = new Set();
    apps.forEach((app) => {
      seen.add(app.id);
      let card = existing[app.id];
      if (!card) {
        card = document.createElement("div");
        card.className = "card";
        card.dataset.appCard = app.id;
        const mono = (app.name || "AP").slice(0, 2).toUpperCase();
        card.innerHTML =
          '<div class="mixer-head">' +
            '<div class="mixer-title-wrap">' +
              '<span class="app-mono"></span>' +
              '<div><div class="mixer-name"></div><div class="mixer-sub"></div></div>' +
            '</div>' +
            '<div style="display:flex;align-items:center;gap:6px">' +
              '<button class="pin-btn" type="button" title="Fixar">★</button>' +
              '<span class="mono-val app-vol-label"></span>' +
            '</div>' +
          '</div>' +
          '<div class="slider-row">' +
            '<button class="chip-btn app-mute-btn" type="button">MUTE</button>' +
            '<input class="vol-slider app-vol-slider" type="range" min="0" max="100" step="1">' +
            '<button class="chip-btn chip-sm app-minus" type="button">-5</button>' +
            '<button class="chip-btn chip-sm app-plus" type="button">+5</button>' +
          '</div>';
        card.querySelector(".app-mono").textContent = mono;

        const slider = card.querySelector(".app-vol-slider");
        const key = "app:" + app.id;
        slider.addEventListener("pointerdown", () => { state.activeSliderKey = key; });
        slider.addEventListener("touchstart", () => { state.activeSliderKey = key; }, { passive: true });
        slider.addEventListener("input", () => {
          card.querySelector(".app-vol-label").textContent = slider.value + "%";
          sendSliderCoalesced(key, "app_vol_set", { id: app.id, level: Number(slider.value) }, false);
        });
        slider.addEventListener("change", () => {
          sendSliderCoalesced(key, "app_vol_set", { id: app.id, level: Number(slider.value) }, true);
          state.activeSliderKey = null;
        });
        const releaseSlider = () => { if (state.activeSliderKey === key) state.activeSliderKey = null; };
        slider.addEventListener("pointerup", releaseSlider);
        slider.addEventListener("touchend", releaseSlider);

        card.querySelector(".app-mute-btn").addEventListener("click", () => sendCmd("app_mute", { id: app.id }));
        card.querySelector(".app-minus").addEventListener("click", () => sendCmd("app_vol", { id: app.id, delta: -5 }));
        card.querySelector(".app-plus").addEventListener("click", () => sendCmd("app_vol", { id: app.id, delta: 5 }));
        card.querySelector(".pin-btn").addEventListener("click", () => sendCmd("app_pin", { id: app.id }));
        list.appendChild(card);
      }

      card.querySelector(".mixer-name").textContent = app.name || app.id;
      card.querySelector(".mixer-sub").textContent = app.id;
      card.querySelector(".pin-btn").classList.toggle("pinned", !!app.pin);
      card.querySelector(".app-mute-btn").classList.toggle("chip-muted-on", !!app.mute);
      if (state.activeSliderKey !== "app:" + app.id) {
        card.querySelector(".app-vol-slider").value = app.vol;
        card.querySelector(".app-vol-label").textContent = app.mute ? "MUTE" : app.vol + "%";
      }
      list.appendChild(card);
    });

    Object.keys(existing).forEach((id) => {
      if (!seen.has(id)) existing[id].remove();
    });
  }

  function macroIconSvg(type) {
    switch (type) {
      case "mic_mute": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/></svg>';
      case "screenshot": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>';
      case "lock_screen": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>';
      case "desktop_prev": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="15 18 9 12 15 6"/></svg>';
      case "desktop_next": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="9 18 15 12 9 6"/></svg>';
      case "switch_window": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="4" width="14" height="12" rx="2"/><rect x="8" y="8" width="14" height="12" rx="2"/></svg>';
      case "open_url": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>';
      case "open_app": return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="3"/><polyline points="9 8 15 12 9 16"/></svg>';
      default: return '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>';
    }
  }

  function triggerMacro(item) {
    if (item.confirm) {
      state.pendingConfirm = item;
      $("confirm-title").textContent = "Confirmar: " + item.label;
      $("confirm-msg").textContent = "Esta ação é sensível e será executada diretamente no computador. Deseja continuar?";
      $("modal-confirm").classList.remove("hidden");
      return;
    }
    sendCmd("macro_run", { id: item.id });
  }

  function buildMacroButton(item) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "macro-pad";
    btn.innerHTML =
      (item.confirm ? '<span class="macro-pad-confirm" title="Requer confirmação"></span>' : "") +
      macroIconSvg(item.type) +
      '<span class="macro-pad-label"></span>';
    btn.querySelector(".macro-pad-label").textContent = item.label || item.id;
    btn.addEventListener("click", () => triggerMacro(item));
    return btn;
  }

  function renderMacros() {
    const pages = state.macrosPages || [];
    const ovGrid = $("ov-macros-grid");
    const tabs = $("macro-page-tabs");
    const fullGrid = $("macros-full-grid");

    ovGrid.innerHTML = "";
    const favItems = (pages[0] && pages[0].items) ? pages[0].items.slice(0, 6) : [];
    favItems.forEach((it) => ovGrid.appendChild(buildMacroButton(it)));

    if (state.macroPageIdx >= pages.length) state.macroPageIdx = 0;
    tabs.innerHTML = "";
    pages.forEach((p, idx) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "page-tab" + (idx === state.macroPageIdx ? " active" : "");
      b.textContent = p.name || ("Pág " + (idx + 1));
      b.addEventListener("click", () => {
        state.macroPageIdx = idx;
        renderMacros();
      });
      tabs.appendChild(b);
    });

    fullGrid.innerHTML = "";
    const activePage = pages[state.macroPageIdx];
    if (activePage && activePage.items) {
      activePage.items.forEach((it) => fullGrid.appendChild(buildMacroButton(it)));
    }
  }

  function renderTelemetry(payload) {
    const s = payload && payload.sys ? payload.sys : null;
    if (!s || !s.valid) return;
    state.sys = s;

    $("ov-cpu").textContent = s.cpu >= 0 ? s.cpu + "%" : "--";
    $("ov-gpu").textContent = s.gpu >= 0 ? s.gpu + "%" : "--";
    $("ov-ram").textContent = s.ram >= 0 ? s.ram + "%" : "--";
    $("ov-disk").textContent = s.disk_p >= 0 ? s.disk_p + "%" : "--";

    $("sys-cpu-val").textContent = s.cpu >= 0 ? s.cpu + "%" : "--";
    $("sys-cpu-bar").style.width = Math.max(0, Math.min(100, s.cpu || 0)) + "%";
    $("sys-cpu-temp").textContent = s.ctemp >= 0 ? s.ctemp + "°C" : "";

    $("sys-gpu-val").textContent = s.gpu >= 0 ? s.gpu + "%" : "N/A";
    $("sys-gpu-bar").style.width = Math.max(0, Math.min(100, s.gpu >= 0 ? s.gpu : 0)) + "%";
    $("sys-gpu-temp").textContent = s.gtemp >= 0 ? s.gtemp + "°C" : "";

    $("sys-ram-val").textContent = s.ram >= 0 ? s.ram + "%" : "--";
    $("sys-ram-bar").style.width = Math.max(0, Math.min(100, s.ram || 0)) + "%";
    $("sys-ram-detail").textContent = s.ram_t > 0 ? s.ram_u.toFixed(1) + "/" + s.ram_t.toFixed(0) + " GB" : "";

    $("sys-disk-val").textContent = s.disk_p >= 0 ? s.disk_p + "%" : "--";
    $("sys-disk-bar").style.width = Math.max(0, Math.min(100, s.disk_p || 0)) + "%";
    $("sys-disk-detail").textContent = s.disk_f >= 0 ? s.disk_f + " GB livres" : "";

    $("sys-rx").textContent = fmtRate(s.rx);
    $("sys-tx").textContent = fmtRate(s.tx);
    $("sys-up").textContent = fmtUptime(s.up);

    const plist = $("sys-procs-list");
    plist.innerHTML = "";
    (s.top || []).slice(0, 8).forEach((p) => {
      const row = document.createElement("div");
      row.className = "proc-row";
      const name = document.createElement("span");
      name.className = "proc-name";
      name.textContent = p.n || p.name || "?";
      const cpu = document.createElement("span");
      cpu.className = "proc-cpu";
      cpu.textContent = (p.c != null ? p.c : p.cpu) + "%";
      row.appendChild(name);
      row.appendChild(cpu);
      plist.appendChild(row);
    });
  }

  let prefsSyncedOnce = false;
  function applyStatePayload(data) {
    state.connected = true;
    if (data.clock && data.clock.epoch_ms) {
      state.clockOffsetMs = data.clock.epoch_ms - Date.now();
      state.clockUtcOffsetMin = data.clock.utc_offset_min;
      renderClock();
    }
    if (data.me) {
      state.authenticated = !!data.me.authenticated;
      state.deviceId = data.me.device_id || "";
      state.remoteAllowed = !!(data.me.permissions && data.me.permissions.remote_input);
      if (state.authenticated && data.me.prefs && !prefsSyncedOnce) {
        prefsSyncedOnce = true;
        if (data.me.prefs.sensitivity) state.prefs.sensitivity = Number(data.me.prefs.sensitivity);
        applyThemeLocal(data.me.prefs.theme || state.prefs.theme, data.me.prefs.accent || state.prefs.accent);
      }
    }
    updateAuthUi();

    if (data.media) renderMedia(data.media);
    if (data.audio) renderAudio(data.audio);
    if (data.macros_rev !== state.lastMacrosRev) {
      state.lastMacrosRev = data.macros_rev;
      fetchStatic();
    }
  }

  async function fetchStatic() {
    try {
      const st = await apiGet("/api/static");
      state.macrosPages = (st.macros && st.macros.pages) ? st.macros.pages : [];
      if (st.server && st.server.host) {
        $("sys-host-label").textContent = st.server.host + " (" + st.server.os + ")";
      }
      renderMacros();
    } catch (_) {}
  }

  async function pollState() {
    if (!state.active) return;
    try {
      const data = await apiGet("/api/state");
      applyStatePayload(data);
    } catch (_) {
      state.connected = false;
      updateAuthUi();
    }
  }

  async function pollTelemetry() {
    if (!state.active) return;
    if (state.tab !== "overview" && state.tab !== "system") return;
    try {
      const data = await apiGet("/api/telemetry");
      renderTelemetry(data);
    } catch (_) {}
  }

  // Tab Navigation
  function switchTab(tabName) {
    const prev = state.tab;
    state.tab = tabName;
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === "tab-" + tabName);
    });
    document.querySelectorAll(".nav-item").forEach((n) => {
      n.classList.toggle("active", n.dataset.tab === tabName);
    });

    if (tabName === "remote") {
      if (bridge && state.authenticated && state.remoteAllowed) {
        bridge.remoteConnect();
      }
      updateRemoteUi();
    } else if (prev === "remote") {
      releaseAllRemoteLocal();
      if (bridge) bridge.remoteDisconnect();
    }

    if (tabName === "system" || tabName === "overview") {
      pollTelemetry();
    }
  }

  // Pocket Remote UI & Touchpad / Keyboard Engine
  function updateRemoteUi() {
    const pill = $("rem-status-pill");
    const detail = $("rem-status-detail");
    const deniedBox = $("rem-denied-box");
    const cmdCode = $("rem-auth-cmd");
    if (!pill) return;

    if (!bridge) {
      pill.textContent = "APP ANDROID";
      pill.className = "pill pill-warn";
      detail.textContent = "Touchpad TCP nativo requer CardDeckPocket.apk";
      deniedBox.classList.add("hidden");
      return;
    }

    const showDenied = state.authenticated && (!state.remoteAllowed || state.remoteState === "DENIED");
    deniedBox.classList.toggle("hidden", !showDenied);
    if (showDenied && cmdCode) {
      const did = state.deviceId || "<device_id>";
      cmdCode.textContent = ".\\companion\\devices.ps1 allow-remote -DeviceId " + did;
    }

    if (state.remoteState === "CONNECTED") {
      pill.textContent = "CONECTADO";
      pill.className = "pill pill-ok";
      detail.textContent = "Touchpad ativo (TCP :47324)";
    } else if (state.remoteState === "BUSY") {
      pill.textContent = "EM USO";
      pill.className = "pill pill-warn";
      detail.textContent = state.remoteDetail || "Mouse Bridge ativo no Genesis";
    } else if (showDenied) {
      pill.textContent = "SEM PERMISSÃO";
      pill.className = "pill pill-err";
      detail.textContent = "Autorize no PC";
    } else if (state.remoteState === "CONNECTING") {
      pill.textContent = "CONECTANDO";
      pill.className = "pill pill-warn";
      detail.textContent = state.remoteDetail || "Autenticando...";
    } else {
      pill.textContent = "OFFLINE";
      pill.className = "pill pill-warn";
      detail.textContent = state.remoteDetail || "Aguardando conexão";
    }
  }

  function releaseAllRemoteLocal() {
    if (state.dragLocked) {
      state.dragLocked = false;
      $("btn-mouse-drag").classList.remove("active");
    }
    Object.keys(state.activeMods).forEach((m) => { state.activeMods[m] = false; });
    document.querySelectorAll(".key-mod").forEach((b) => b.classList.remove("active"));
    if (bridge) bridge.remoteReleaseAll();
  }

  function initTouchpad() {
    const pad = $("touchpad-area");
    const scrollStrip = $("scroll-strip");
    if (!pad) return;

    let mode = "idle"; // idle | move | scroll | drag
    let startX = 0, startY = 0, lastX = 0, lastY = 0;
    let accumX = 0, accumY = 0, scrollAccumX = 0, scrollAccumY = 0;
    let movedDist = 0;
    let touchStartTs = 0;
    let maxTouches = 0;
    let lastTapTs = 0;
    let dragFromDoubleTap = false;

    pad.addEventListener("touchstart", (e) => {
      e.preventDefault();
      pad.classList.add("touching");
      const n = e.touches.length;
      if (n > maxTouches) maxTouches = n;

      if (n === 1) {
        const t = e.touches[0];
        startX = lastX = t.clientX;
        startY = lastY = t.clientY;
        accumX = accumY = 0;
        movedDist = 0;
        touchStartTs = Date.now();
        if (touchStartTs - lastTapTs < 260 && bridge) {
          // Double-tap-and-hold initiates click & drag
          dragFromDoubleTap = true;
          mode = "drag";
          bridge.remoteButton("L", true);
        } else {
          dragFromDoubleTap = false;
          mode = "move";
        }
      } else if (n === 2) {
        if (dragFromDoubleTap && bridge) {
          bridge.remoteButton("L", false);
          dragFromDoubleTap = false;
        }
        const t0 = e.touches[0], t1 = e.touches[1];
        lastX = (t0.clientX + t1.clientX) / 2;
        lastY = (t0.clientY + t1.clientY) / 2;
        scrollAccumX = scrollAccumY = 0;
        mode = "scroll";
      }
    }, { passive: false });

    pad.addEventListener("touchmove", (e) => {
      e.preventDefault();
      if (!bridge) return;
      const n = e.touches.length;
      if (n === 1 && (mode === "move" || mode === "drag")) {
        const t = e.touches[0];
        const rawDx = t.clientX - lastX;
        const rawDy = t.clientY - lastY;
        lastX = t.clientX;
        lastY = t.clientY;
        movedDist += Math.hypot(rawDx, rawDy);

        // Mild velocity boost for comfortable one-hand sweep across wide desktop monitors
        const speed = Math.hypot(rawDx, rawDy);
        const boost = speed > 14 ? 1.45 : (speed > 6 ? 1.18 : 1.0);
        const mult = state.prefs.sensitivity * boost;
        accumX += rawDx * mult;
        accumY += rawDy * mult;
        const sendDx = Math.trunc(accumX);
        const sendDy = Math.trunc(accumY);
        if (sendDx !== 0 || sendDy !== 0) {
          accumX -= sendDx;
          accumY -= sendDy;
          bridge.remoteMove(sendDx, sendDy);
        }
      } else if (n >= 2 && mode === "scroll") {
        const t0 = e.touches[0], t1 = e.touches[1];
        const cx = (t0.clientX + t1.clientX) / 2;
        const cy = (t0.clientY + t1.clientY) / 2;
        const dx = cx - lastX;
        const dy = cy - lastY;
        lastX = cx;
        lastY = cy;
        movedDist += Math.hypot(dx, dy);

        const dir = state.prefs.natural_scroll ? 1 : -1;
        scrollAccumY += dy * 2.8 * dir;
        scrollAccumX += dx * 2.2 * -dir;
        const sy = Math.trunc(scrollAccumY);
        const sx = Math.trunc(scrollAccumX);
        if (Math.abs(sy) >= 18 || Math.abs(sx) >= 18) {
          scrollAccumY -= sy;
          scrollAccumX -= sx;
          bridge.remoteScroll(Math.abs(sx) >= 18 ? sx : 0, Math.abs(sy) >= 18 ? sy : 0);
        }
      }
    }, { passive: false });

    const finishTouch = (e) => {
      e.preventDefault();
      if (e.touches.length > 0) return;
      pad.classList.remove("touching");
      const elapsed = Date.now() - touchStartTs;

      if (dragFromDoubleTap && bridge) {
        bridge.remoteButton("L", false);
        dragFromDoubleTap = false;
      } else if (bridge && elapsed < 240 && movedDist < 12) {
        if (maxTouches >= 2) {
          bridge.remoteClick("R");
        } else {
          bridge.remoteClick("L");
          lastTapTs = Date.now();
        }
      }
      mode = "idle";
      maxTouches = 0;
    };
    pad.addEventListener("touchend", finishTouch, { passive: false });
    pad.addEventListener("touchcancel", finishTouch, { passive: false });

    // Dedicated One-Hand Vertical Scroll Strip
    let sLastY = 0, sAccum = 0;
    scrollStrip.addEventListener("touchstart", (e) => {
      e.preventDefault();
      scrollStrip.classList.add("touching");
      sLastY = e.touches[0].clientY;
      sAccum = 0;
    }, { passive: false });
    scrollStrip.addEventListener("touchmove", (e) => {
      e.preventDefault();
      if (!bridge) return;
      const y = e.touches[0].clientY;
      const dy = y - sLastY;
      sLastY = y;
      sAccum += dy * 3.4;
      const sy = Math.trunc(sAccum);
      if (Math.abs(sy) >= 16) {
        sAccum -= sy;
        bridge.remoteScroll(0, sy);
      }
    }, { passive: false });
    const endScrollStrip = () => scrollStrip.classList.remove("touching");
    scrollStrip.addEventListener("touchend", endScrollStrip);
    scrollStrip.addEventListener("touchcancel", endScrollStrip);

    // Physical-style mouse buttons below touchpad
    const btnL = $("btn-mouse-left");
    const btnR = $("btn-mouse-right");
    const btnDrag = $("btn-mouse-drag");

    btnL.addEventListener("touchstart", (e) => {
      e.preventDefault();
      btnL.classList.add("active");
      if (bridge) bridge.remoteButton("L", true);
    }, { passive: false });
    const upL = (e) => {
      e.preventDefault();
      btnL.classList.remove("active");
      if (bridge) bridge.remoteButton("L", false);
    };
    btnL.addEventListener("touchend", upL, { passive: false });
    btnL.addEventListener("touchcancel", upL, { passive: false });

    btnR.addEventListener("click", () => { if (bridge) bridge.remoteClick("R"); });

    btnDrag.addEventListener("click", () => {
      if (!bridge) return;
      state.dragLocked = !state.dragLocked;
      btnDrag.classList.toggle("active", state.dragLocked);
      bridge.remoteButton("L", state.dragLocked);
    });

    // Keyboard drawer (opt-in, never logs or persists typed content)
    $("btn-rem-kbd").addEventListener("click", () => {
      const dr = $("rem-kbd-drawer");
      dr.classList.toggle("hidden");
      if (!dr.classList.contains("hidden")) {
        $("rem-text-input").focus();
      }
    });

    const txtInput = $("rem-text-input");
    let composing = false;
    txtInput.addEventListener("compositionstart", () => { composing = true; });
    txtInput.addEventListener("compositionend", () => {
      composing = false;
      flushTypedInput();
    });
    const flushTypedInput = () => {
      if (composing || !bridge) return;
      const val = txtInput.value;
      if (!val) return;
      txtInput.value = "";
      bridge.remoteText(val);
      clearStickyMods();
    };
    txtInput.addEventListener("input", flushTypedInput);
    txtInput.addEventListener("keydown", (e) => {
      if (!bridge) return;
      if (e.key === "Backspace" && !txtInput.value) {
        e.preventDefault();
        bridge.remoteKey("backspace", "P");
      } else if (e.key === "Enter") {
        e.preventDefault();
        flushTypedInput();
        bridge.remoteKey("enter", "P");
        clearStickyMods();
      }
    });

    $("btn-rem-send-enter").addEventListener("click", () => {
      flushTypedInput();
      if (bridge) bridge.remoteKey("enter", "P");
      clearStickyMods();
    });

    function clearStickyMods() {
      Object.keys(state.activeMods).forEach((m) => {
        if (state.activeMods[m]) {
          state.activeMods[m] = false;
          if (bridge) bridge.remoteKey(m, "U");
        }
      });
      document.querySelectorAll(".key-mod").forEach((b) => b.classList.remove("active"));
    }

    document.querySelectorAll("[data-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!bridge) return;
        bridge.remoteKey(btn.dataset.key, "P");
        clearStickyMods();
      });
    });

    document.querySelectorAll("[data-mod]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!bridge) return;
        const m = btn.dataset.mod;
        state.activeMods[m] = !state.activeMods[m];
        btn.classList.toggle("active", state.activeMods[m]);
        bridge.remoteKey(m, state.activeMods[m] ? "D" : "U");
      });
    });

    $("btn-rem-sens").addEventListener("click", () => {
      let idx = SENS_STEPS.findIndex((s) => s > state.prefs.sensitivity + 0.05);
      if (idx < 0) idx = 0;
      state.prefs.sensitivity = SENS_STEPS[idx];
      applyThemeLocal();
      savePrefsToServer({ sensitivity: state.prefs.sensitivity });
      showToast("Sensibilidade " + state.prefs.sensitivity.toFixed(1) + "x");
    });

    $("btn-rem-retry").addEventListener("click", () => {
      pollState().then(() => {
        if (bridge && state.remoteAllowed) bridge.remoteConnect();
      });
    });
  }

  // Settings & Connected Devices Modal
  async function openSettingsModal() {
    $("modal-settings").classList.remove("hidden");
    const androidGrp = $("set-android-group");
    if (bridge) {
      androidGrp.classList.remove("hidden");
      try {
        const info = JSON.parse(bridge.getDeviceInfo() || "{}");
        $("btn-opt-immersive").textContent = info.immersive ? "ON" : "OFF";
        $("btn-opt-immersive").classList.toggle("chip-accent", !!info.immersive);
        $("btn-opt-keep-on").textContent = info.keep_screen_on ? "ON" : "OFF";
        $("btn-opt-keep-on").classList.toggle("chip-accent", !!info.keep_screen_on);
        document.querySelectorAll("#set-orient-row .seg-btn").forEach((b) => {
          b.classList.toggle("active", b.dataset.orient === (info.orientation || "auto"));
        });
        document.querySelectorAll("#set-bright-row .seg-btn").forEach((b) => {
          b.classList.toggle("active", Number(b.dataset.bright) === Number(info.brightness));
        });
        const bat = info.level >= 0
          ? (info.model + " • Android " + info.android_release + " • Bateria " + info.level + "% (" + info.source + ", " + info.temp_c + "°C)")
          : (info.model + " • Android " + info.android_release);
        $("set-battery-line").textContent = bat;
      } catch (_) {}
    } else {
      androidGrp.classList.add("hidden");
    }

    // Load connected devices list
    const dList = $("set-devices-list");
    dList.innerHTML = '<span class="dev-sub">Carregando...</span>';
    try {
      const resp = await apiGet("/api/devices");
      dList.innerHTML = "";
      (resp.devices || []).forEach((d) => {
        const row = document.createElement("div");
        row.className = "dev-row";
        row.innerHTML =
          '<div><div><strong></strong></div><div class="dev-sub"></div></div>' +
          '<span class="pill"></span>';
        row.querySelector("strong").textContent = d.name + (d.device_id === state.deviceId ? " (este)" : "");
        row.querySelector(".dev-sub").textContent =
          d.profile.toUpperCase() + " • " + (d.last_ip || "LAN") + (d.permissions && d.permissions.remote_input ? " • Remote OK" : "");
        const p = row.querySelector(".pill");
        p.textContent = d.online ? "ONLINE" : "IDLE";
        p.className = "pill " + (d.online ? "pill-ok" : "");
        dList.appendChild(row);
      });
      if (!dList.children.length) {
        dList.innerHTML = '<span class="dev-sub">Nenhum dispositivo pareado.</span>';
      }
    } catch (_) {
      dList.innerHTML = '<span class="dev-sub">Pareie o dispositivo para listar o ecossistema.</span>';
    }
  }

  function initEvents() {
    // Bottom nav & quick jump links
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.querySelectorAll("[data-goto]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.goto));
    });
    $("ov-media-open").addEventListener("click", () => switchTab("media"));
    $("ov-vitals-open").addEventListener("click", () => switchTab("system"));

    // Static command buttons
    document.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const act = btn.dataset.action;
        const extra = {};
        if (btn.dataset.delta) extra.delta = Number(btn.dataset.delta);
        sendCmd(act, extra);
      });
    });

    // Master volume sliders (Overview, Media, Mixer)
    [$("ov-vol-slider"), $("med-vol-slider"), $("mix-master-slider")].forEach((sl) => {
      sl.addEventListener("pointerdown", () => { state.activeSliderKey = "master"; });
      sl.addEventListener("touchstart", () => { state.activeSliderKey = "master"; }, { passive: true });
      sl.addEventListener("input", () => {
        const v = Number(sl.value);
        $("ov-vol-val").textContent = v + "%";
        $("med-vol-val").textContent = v + "%";
        $("mix-master-val").textContent = v + "%";
        sendSliderCoalesced("master", "master_vol_set", { level: v }, false);
      });
      sl.addEventListener("change", () => {
        sendSliderCoalesced("master", "master_vol_set", { level: Number(sl.value) }, true);
        state.activeSliderKey = null;
      });
      const done = () => { if (state.activeSliderKey === "master") state.activeSliderKey = null; };
      sl.addEventListener("pointerup", done);
      sl.addEventListener("touchend", done);
    });

    // Media seek bar
    const seekTrack = $("med-seek-track");
    const doSeekAt = (clientX) => {
      const m = state.media;
      if (!m || !m.timeline_valid || !m.can_seek || m.dur <= 0) return;
      const rect = seekTrack.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
      const targetSec = frac * m.dur;
      sendCmd("media_seek", { pos: Math.round(targetSec * 10) / 10 });
    };
    seekTrack.addEventListener("click", (e) => doSeekAt(e.clientX));
    seekTrack.addEventListener("touchend", (e) => {
      if (e.changedTouches && e.changedTouches.length) doSeekAt(e.changedTouches[0].clientX);
    });

    // Pairing form
    $("btn-pair-submit").addEventListener("click", async () => {
      const pin = ($("pair-pin-input").value || "").replace(/\D/g, "");
      const errEl = $("pair-error");
      if (pin.length !== 6) {
        errEl.textContent = "Digite o PIN de 6 dígitos gerado no computador.";
        errEl.classList.remove("hidden");
        return;
      }
      errEl.classList.add("hidden");
      let devName = "CardDeck Pocket";
      if (bridge) {
        try {
          const info = JSON.parse(bridge.getDeviceInfo() || "{}");
          if (info.model) devName = info.model;
        } catch (_) {}
      }
      try {
        const { data } = await apiPost("/api/pair/claim", {
          pin: pin,
          name: devName,
          device_type: "smartphone",
          profile: "pocket"
        });
        if (!data.ok || !data.token) {
          errEl.textContent = data.msg || "PIN inválido ou expirado.";
          errEl.classList.remove("hidden");
          return;
        }
        if (bridge) bridge.savePairing(data.token, data.device_id || "");
        $("pair-pin-input").value = "";
        showToast("Pareado com sucesso!");
        pollState();
      } catch (_) {
        errEl.textContent = "Falha de rede ao parear.";
        errEl.classList.remove("hidden");
      }
    });

    // Settings modal
    $("btn-settings").addEventListener("click", openSettingsModal);
    $("btn-settings-close").addEventListener("click", () => $("modal-settings").classList.add("hidden"));
    $("modal-settings").addEventListener("click", (e) => {
      if (e.target === $("modal-settings")) $("modal-settings").classList.add("hidden");
    });

    document.querySelectorAll("#set-theme-row .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        applyThemeLocal(b.dataset.theme, null);
        savePrefsToServer({ theme: b.dataset.theme });
      });
    });
    document.querySelectorAll("#set-accent-row .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        applyThemeLocal(null, b.dataset.accent);
        savePrefsToServer({ accent: b.dataset.accent });
      });
    });

    $("btn-opt-immersive").addEventListener("click", () => {
      if (!bridge) return;
      const on = $("btn-opt-immersive").textContent !== "ON";
      bridge.setImmersive(on);
      savePrefsToServer({ immersive: on });
      openSettingsModal();
    });
    $("btn-opt-keep-on").addEventListener("click", () => {
      if (!bridge) return;
      const on = $("btn-opt-keep-on").textContent !== "ON";
      bridge.setKeepScreenOn(on);
      savePrefsToServer({ keep_screen_on: on });
      openSettingsModal();
    });
    document.querySelectorAll("#set-orient-row .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        if (!bridge) return;
        bridge.setOrientation(b.dataset.orient);
        savePrefsToServer({ orientation: b.dataset.orient });
        openSettingsModal();
      });
    });
    document.querySelectorAll("#set-bright-row .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        if (!bridge) return;
        bridge.setWindowBrightness(Number(b.dataset.bright));
        openSettingsModal();
      });
    });

    $("btn-rediscover").addEventListener("click", () => {
      $("modal-settings").classList.add("hidden");
      if (bridge) bridge.triggerRediscover();
      else location.reload();
    });
    $("btn-unpair").addEventListener("click", () => {
      if (bridge) bridge.clearPairing();
      state.authenticated = false;
      state.remoteAllowed = false;
      $("modal-settings").classList.add("hidden");
      updateAuthUi();
      showToast("Credencial local removida");
    });

    // Confirmation modal
    $("btn-confirm-cancel").addEventListener("click", () => {
      state.pendingConfirm = null;
      $("modal-confirm").classList.add("hidden");
    });
    $("btn-confirm-ok").addEventListener("click", () => {
      const item = state.pendingConfirm;
      state.pendingConfirm = null;
      $("modal-confirm").classList.add("hidden");
      if (item) sendCmd("macro_run", { id: item.id, confirmed: true });
    });
  }

  // Hooks invoked from native PocketActivity.java
  window.__pocketSetActive = function (isActive) {
    state.active = !!isActive;
    if (!state.active) {
      releaseAllRemoteLocal();
    } else {
      pollState();
      pollTelemetry();
    }
  };

  window.__pocketBack = function () {
    if (!$("modal-settings").classList.contains("hidden")) {
      $("modal-settings").classList.add("hidden");
      return true;
    }
    if (!$("modal-confirm").classList.contains("hidden")) {
      $("modal-confirm").classList.add("hidden");
      return true;
    }
    if (state.tab !== "overview") {
      switchTab("overview");
      return true;
    }
    return false;
  };

  window.__pocketRemoteState = function (st, detail) {
    state.remoteState = st || "OFFLINE";
    state.remoteDetail = detail || "";
    updateRemoteUi();
  };

  // Bootstrap
  try {
    const savedT = localStorage.getItem("cd_pocket_theme");
    const savedA = localStorage.getItem("cd_pocket_accent");
    const savedS = parseFloat(localStorage.getItem("cd_pocket_sens") || "1.4");
    if (savedS >= 0.4 && savedS <= 3.5) state.prefs.sensitivity = savedS;
    applyThemeLocal(savedT || "dark", savedA || "amber");
  } catch (_) {
    applyThemeLocal("dark", "amber");
  }

  initEvents();
  initTouchpad();
  fetchStatic();
  pollState();
  pollTelemetry();

  setInterval(pollState, 1200);
  setInterval(pollTelemetry, 3000);
  setInterval(() => {
    if (!state.active) return;
    renderClock();
    renderTimelineTick();
  }, 1000);
})();
