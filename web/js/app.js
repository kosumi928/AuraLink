/* AuraLink v1.2 — Authentic iOS 18 PWA Controller + Micro-Interaction Feedback */
(() => {
  "use strict";

  const RING_CIRCUMFERENCE = 2 * Math.PI * 30; // r=30 -> 188.495

  const state = {
    token: localStorage.getItem("auralink_token") || "",
    theme: localStorage.getItem("auralink_theme") || "dark",
    soundEnabled: localStorage.getItem("auralink_sound") !== "false",
    pinInput: "",
    pinLength: 4,
    ws: null,
    wsRetryMs: 1500,
    history: [],
    activeTab: "overview",
    usageView: "screentime",
    procSort: "memory",
    currentPath: null,
    parentPath: null,
    fileViewMode: "grid",
    currentModalFile: null,
    autoScreenTimer: null,
    knownBuild: null,
    tunnelStatus: "stopped",
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // ---------- Tactile Micro-Feedback Engine (Web Audio Taptic + Dynamic Island + HUD + Ripple) ----------
  let audioCtx = null;
  function getAudioCtx() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) audioCtx = new AC();
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function playTaptic(type = "tap") {
    if (!state.soundEnabled) return;
    try {
      const ctx = getAudioCtx();
      if (!ctx) return;
      const now = ctx.currentTime;

      if (type === "tap") {
        // Ultra-subtle 12ms iOS keyboard click pop
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(760, now);
        osc.frequency.exponentialRampToValueAtTime(220, now + 0.015);
        gain.gain.setValueAtTime(0.045, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.018);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.02);
      } else if (type === "success") {
        // Soft two-note Apple Pay style chime
        [880, 1318.5].forEach((freq, i) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = "sine";
          const t = now + i * 0.075;
          osc.frequency.setValueAtTime(freq, t);
          gain.gain.setValueAtTime(0.055, t);
          gain.gain.exponentialRampToValueAtTime(0.001, t + 0.16);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(t);
          osc.stop(t + 0.17);
        });
      } else if (type === "error") {
        // Soft double low thud
        [190, 145].forEach((freq, i) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = "triangle";
          const t = now + i * 0.09;
          osc.frequency.setValueAtTime(freq, t);
          gain.gain.setValueAtTime(0.06, t);
          gain.gain.exponentialRampToValueAtTime(0.001, t + 0.09);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(t);
          osc.stop(t + 0.1);
        });
      }
    } catch (_) {}
  }

  // Soft tap ripple effect on buttons & control center tiles
  document.addEventListener("pointerdown", (e) => {
    const target = e.target.closest(".btn, .remote-btn, .upload-tile");
    if (!target) return;
    const rect = target.getBoundingClientRect();
    const size = Math.max(rect.width, rect.height) * 0.65;
    const ripple = document.createElement("span");
    ripple.className = "tap-ripple";
    ripple.style.width = `${size}px`;
    ripple.style.height = `${size}px`;
    ripple.style.left = `${e.clientX - rect.left - size / 2}px`;
    ripple.style.top = `${e.clientY - rect.top - size / 2}px`;
    target.appendChild(ripple);
    setTimeout(() => ripple.remove(), 500);
  });

  // Dynamic Island Notification Pill
  const ISLAND_ICONS = {
    success: '<svg class="sf" style="width:14px;height:14px;" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg>',
    info:    '<svg class="sf" style="width:14px;height:14px;" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
    warn:    '<svg class="sf" style="width:14px;height:14px;" viewBox="0 0 24 24"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    error:   '<svg class="sf" style="width:14px;height:14px;" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  };

  let islandTimer = null;
  function showToast(msg, type = "info", duration = 2600) {
    // Allow legacy signature showToast(msg, number)
    if (typeof type === "number") {
      duration = type;
      type = msg.startsWith("✅") ? "success" : (msg.startsWith("❌") ? "error" : "info");
    }
    const cleanMsg = String(msg || "").replace(/^[✅❌⚠️♻️✨]\s*/, "");
    const island = $("#dynamicIsland");
    const ico = $("#islandIco");
    ico.className = `island-ico ${type}`;
    ico.innerHTML = ISLAND_ICONS[type] || ISLAND_ICONS.info;
    $("#islandText").textContent = cleanMsg;
    island.classList.add("show");
    clearTimeout(islandTimer);
    islandTimer = setTimeout(() => island.classList.remove("show"), duration);
  }

  let hudTimer = null;
  function showHudBurst(svgHtml, label) {
    const hud = $("#hudOverlay");
    $("#hudIcon").innerHTML = svgHtml;
    $("#hudLabel").textContent = label;
    hud.classList.add("show");
    clearTimeout(hudTimer);
    hudTimer = setTimeout(() => hud.classList.remove("show"), 780);
  }

  // ---------- Theme Management (iOS Dark / Light) ----------
  function applyTheme(theme) {
    state.theme = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", state.theme);
    localStorage.setItem("auralink_theme", state.theme);
    const meta = $("#themeColorMeta");
    if (meta) meta.setAttribute("content", state.theme === "light" ? "#f2f2f7" : "#000000");
    $$("[data-theme-set]").forEach((b) => b.classList.toggle("active", b.dataset.themeSet === state.theme));
    const icon = $("#themeSunMoon");
    if (icon) {
      icon.innerHTML = state.theme === "dark"
        ? '<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>'
        : '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>';
    }
    setTimeout(drawPerfChart, 60);
  }

  applyTheme(state.theme);
  $("#soundFeedbackToggle").checked = state.soundEnabled;

  $("#btnQuickTheme").addEventListener("click", () => {
    playTaptic("tap");
    applyTheme(state.theme === "dark" ? "light" : "dark");
    showToast(state.theme === "dark" ? "已切換為 iOS 深色模式" : "已切換為 iOS 淺色模式", "info", 1800);
  });

  $$("[data-theme-set]").forEach((btn) => {
    btn.addEventListener("click", () => {
      playTaptic("tap");
      applyTheme(btn.dataset.themeSet);
    });
  });

  $("#soundFeedbackToggle").addEventListener("change", (e) => {
    state.soundEnabled = e.target.checked;
    localStorage.setItem("auralink_sound", String(state.soundEnabled));
    if (state.soundEnabled) playTaptic("success");
    showToast(state.soundEnabled ? "已開啟操作微音效回饋" : "已關閉操作微音效回饋", "info", 1800);
  });

  // ---------- Helpers ----------
  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let idx = 0;
    let val = bytes;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx++;
    }
    return `${val.toFixed(idx === 0 ? 0 : val >= 100 ? 0 : 1)} ${units[idx]}`;
  }

  function formatSpeed(bps) { return `${formatBytes(bps)}/s`; }

  function formatDuration(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (d > 0) return `${d}天 ${h}時`;
    if (h > 0) return `${h}小時 ${m}分`;
    if (m > 0) return `${m}分 ${s}秒`;
    return `${s}秒`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function authHeaders() {
    const h = {};
    if (state.token) h["Authorization"] = `Bearer ${state.token}`;
    return h;
  }

  function authQuery(baseUrl) {
    if (!state.token) return baseUrl;
    const sep = baseUrl.includes("?") ? "&" : "?";
    return `${baseUrl}${sep}token=${encodeURIComponent(state.token)}`;
  }

  async function apiFetch(url, options = {}) {
    const headers = { ...authHeaders(), ...(options.headers || {}) };
    const res = await fetch(url, { ...options, headers, credentials: "same-origin" });
    if (res.status === 401) {
      handleUnauthorized();
      throw new Error("登入已過期，請重新輸入 PIN 碼");
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        detail = j.detail || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    const ct = res.headers.get("content-type") || "";
    return ct.includes("application/json") ? res.json() : res;
  }

  // ---------- Service Worker ----------
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  // ---------- iOS Passcode Screen ----------
  function renderPinDots(statusClass = "") {
    const container = $("#pinDots");
    const count = Math.max(state.pinLength, state.pinInput.length);
    container.innerHTML = "";
    for (let i = 0; i < count; i++) {
      const dot = document.createElement("div");
      const filled = i < state.pinInput.length;
      dot.className = "pin-dot" + (filled ? " filled" : "") + (statusClass ? ` ${statusClass}` : "");
      container.appendChild(dot);
    }
  }

  function shakePinError(msg) {
    playTaptic("error");
    $("#pinError").textContent = msg;
    renderPinDots("error");
    const dots = $("#pinDots");
    dots.classList.remove("shake");
    void dots.offsetWidth;
    dots.classList.add("shake");
    setTimeout(() => {
      state.pinInput = "";
      renderPinDots();
    }, 450);
  }

  function handleUnauthorized() {
    if (state.ws) {
      try { state.ws.close(); } catch (_) {}
      state.ws = null;
    }
    stopAutoScreen();
    state.token = "";
    localStorage.removeItem("auralink_token");
    state.pinInput = "";
    renderPinDots();
    $("#appShell").classList.add("hidden");
    $("#pinScreen").classList.remove("hidden");
  }

  async function submitPin() {
    if (state.pinInput.length < 4) {
      shakePinError("請輸入至少 4 位數 PIN 碼");
      return;
    }
    $("#pinError").textContent = "";
    try {
      const ua = navigator.userAgent.includes("iPhone") ? "iPhone" : (navigator.userAgent.includes("iPad") ? "iPad" : "瀏覽器裝置");
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          pin: state.pinInput,
          device_label: ua,
          remember: $("#pinRemember").checked,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        shakePinError(data.detail || "PIN 碼錯誤");
        return;
      }
      playTaptic("success");
      renderPinDots("success");
      state.token = data.token;
      if ($("#pinRemember").checked) {
        localStorage.setItem("auralink_token", data.token);
      }
      setTimeout(() => {
        state.pinInput = "";
        enterMainApp(data.device_name);
        showToast("已安全連線至電腦", "success", 2200);
      }, 240);
    } catch (_) {
      shakePinError("無法連線到電腦伺服器");
    }
  }

  $$(".pin-key").forEach((btn) => {
    btn.addEventListener("click", () => {
      playTaptic("tap");
      const k = btn.dataset.key;
      $("#pinError").textContent = "";
      if (k === "clear") state.pinInput = "";
      else if (k === "back") state.pinInput = state.pinInput.slice(0, -1);
      else if (state.pinInput.length < 6) state.pinInput += k;
      renderPinDots();
      if (state.pinInput.length === state.pinLength) submitPin();
    });
  });

  $("#pinSubmitBtn").addEventListener("click", () => {
    playTaptic("tap");
    submitPin();
  });

  document.addEventListener("keydown", (e) => {
    if ($("#pinScreen").classList.contains("hidden")) return;
    if (e.key >= "0" && e.key <= "9" && state.pinInput.length < 6) {
      playTaptic("tap");
      state.pinInput += e.key;
      renderPinDots();
      if (state.pinInput.length === state.pinLength) submitPin();
    } else if (e.key === "Backspace") {
      state.pinInput = state.pinInput.slice(0, -1);
      renderPinDots();
    } else if (e.key === "Enter") {
      submitPin();
    }
  });

  // ---------- Boot ----------
  async function boot() {
    try {
      const status = await fetch("/api/auth/status", {
        headers: authHeaders(),
        credentials: "same-origin",
      }).then((r) => r.json());

      state.pinLength = status.pin_length || 4;
      if (status.version) {
        state.knownBuild = status.version.build;
        $("#headerVersion").textContent = `v${status.version.version}`;
      }
      $("#pinSubtitle").textContent = `連線至 ${status.device_name || "Windows 電腦"} · 輸入 ${state.pinLength} 位數 PIN 碼`;
      renderPinDots();

      if (status.authenticated) {
        if (status.token && !state.token) {
          state.token = status.token;
          try { localStorage.setItem("auralink_token", status.token); } catch (_) {}
        }
        if (status.interactive_desktop === false) {
          $("#isolatedDesktopWarn").classList.remove("hidden");
        }
        enterMainApp(status.device_name);
      } else {
        $("#pinScreen").classList.remove("hidden");
      }
    } catch (_) {
      $("#pinScreen").classList.remove("hidden");
      $("#pinError").textContent = "無法連線到電腦伺服器";
    }
  }

  function enterMainApp(deviceName) {
    $("#pinScreen").classList.add("hidden");
    $("#appShell").classList.remove("hidden");
    if (deviceName) $("#headerDeviceName").textContent = deviceName;
    connectWebSocket();
    loadMonitors();
    loadFiles(null);
    loadUpdaterStatus();
    loadTunnelStatus();
  }

  // ---------- WebSocket Telemetry ----------
  function connectWebSocket() {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${location.host}/ws/telemetry?token=${encodeURIComponent(state.token)}`;
    setConnState("warn", "連線中...");

    const ws = new WebSocket(wsUrl);
    state.ws = ws;

    ws.onopen = () => {
      state.wsRetryMs = 1500;
      setConnState("online", "即時監控中");
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "init") {
          state.history = msg.history || [];
          if (msg.version) checkBuildUpdate(msg.version);
          renderTelemetry(msg.snapshot, msg.current_app);
        } else if (msg.type === "tick") {
          const s = msg.snapshot;
          if (s && s.cpu && s.memory) {
            const gpuUtil = s.gpu && s.gpu.length ? s.gpu[0].utilization : 0;
            state.history.push({
              t: s.timestamp,
              cpu: s.cpu.percent,
              ram: s.memory.percent,
              gpu: gpuUtil,
            });
            if (state.history.length > 60) state.history.shift();
          }
          renderTelemetry(msg.snapshot, msg.current_app);
        }
      } catch (_) {}
    };

    ws.onclose = (ev) => {
      if (ev.code === 4401) {
        handleUnauthorized();
        return;
      }
      setConnState("warn", "重新連線中...");
      setTimeout(() => {
        if (!$("#appShell").classList.contains("hidden")) connectWebSocket();
      }, state.wsRetryMs);
      state.wsRetryMs = Math.min(state.wsRetryMs * 1.5, 8000);
    };
  }

  function setConnState(type, text) {
    $("#connDot").className = "status-dot " + type;
    $("#connText").textContent = text;
  }

  function checkBuildUpdate(ver) {
    $("#headerVersion").textContent = `v${ver.version}`;
    if (state.knownBuild !== null && ver.build > state.knownBuild) {
      showToast("偵測到電腦端新版，正在自動更新...", "success", 3200);
      setTimeout(() => forceRefreshPwa(), 1600);
    }
    state.knownBuild = ver.build;
  }

  function setRing(el, pct, defaultColor) {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    const offset = RING_CIRCUMFERENCE * (1 - clamped / 100);
    el.style.strokeDashoffset = offset.toFixed(1);
    if (clamped >= 88) el.setAttribute("stroke", "#ff453a");
    else if (clamped >= 70) el.setAttribute("stroke", "#ff9f0a");
    else el.setAttribute("stroke", defaultColor);
  }

  function barColorClass(pct) {
    if (pct >= 85) return "rose";
    if (pct >= 65) return "amber";
    return "";
  }

  function renderTelemetry(snap, currentApp) {
    if (!snap || !snap.cpu) return;

    if (currentApp) {
      $("#activeStateTag").textContent = currentApp.is_idle ? "目前閒置" : "正在使用";
      $("#activeAppName").textContent = currentApp.display_name || currentApp.app;
      $("#activeWindowTitle").textContent = currentApp.window_title || "使用中";
    }

    // CPU Ring
    const cpuPct = Math.round(snap.cpu.percent);
    $("#cpuPct").textContent = cpuPct;
    $("#cpuSub").textContent = snap.cpu.freq_mhz ? `${(snap.cpu.freq_mhz / 1000).toFixed(2)} GHz` : `${snap.cpu.cores_logical} 執行緒`;
    $("#cpuCoresBadge").textContent = `${snap.cpu.cores_physical}C / ${snap.cpu.cores_logical}T`;
    setRing($("#ringCpu"), snap.cpu.percent, "#0a84ff");

    // RAM Ring
    const ramPct = Math.round(snap.memory.percent);
    $("#ramPct").textContent = ramPct;
    $("#ramSub").textContent = `${snap.memory.used_gb}/${snap.memory.total_gb}G`;
    setRing($("#ringRam"), snap.memory.percent, "#5e5ce6");

    // GPU Ring
    if (snap.gpu && snap.gpu.length > 0) {
      const g = snap.gpu[0];
      $("#gpuPct").textContent = Math.round(g.utilization);
      $("#gpuUnit").textContent = "%";
      $("#gpuTemp").textContent = `${Math.round(g.temperature_c)}°`;
      $("#gpuSub").textContent = `${(g.memory_used_mb / 1024).toFixed(1)}/${(g.memory_total_mb / 1024).toFixed(0)}G VRAM`;
      setRing($("#ringGpu"), g.utilization, "#30d158");
    } else {
      $("#gpuPct").textContent = "--";
      $("#gpuUnit").textContent = "";
      $("#gpuTemp").textContent = "";
      $("#gpuSub").textContent = "內建顯卡";
      setRing($("#ringGpu"), 0, "#30d158");
    }

    // Network & Disk IO
    $("#netDown").textContent = formatSpeed(snap.network.down_bps);
    $("#netUp").textContent = formatSpeed(snap.network.up_bps);
    $("#netTotal").textContent = `↓${snap.network.total_recv_gb}G`;
    $("#diskRead").textContent = formatSpeed(snap.disk_io.read_bps);
    $("#diskWrite").textContent = formatSpeed(snap.disk_io.write_bps);

    // System & Uptime
    if (snap.system) {
      $("#headerDeviceName").textContent = snap.system.hostname;
      $("#uptimeBadge").textContent = `已開機 ${formatDuration(snap.system.uptime_seconds)}`;
      $("#sysCpuName").textContent = snap.system.cpu_brand;
      $("#sysOsName").textContent = snap.system.os;
    }

    // Disks
    $("#disksContainer").innerHTML = (snap.disks || [])
      .map(
        (d) => `
      <div style="margin-bottom: 12px;">
        <div style="display:flex; justify-content:space-between; font-size:12.5px;">
          <strong>${escapeHtml(d.mountpoint)} <span style="font-weight:400; color:var(--text-secondary);">(${escapeHtml(d.fstype)})</span></strong>
          <span style="color:var(--text-secondary)">${d.used_gb} / ${d.total_gb} GB (${d.percent}%)</span>
        </div>
        <div class="bar-track">
          <div class="bar-fill ${barColorClass(d.percent)}" style="width:${d.percent}%"></div>
        </div>
      </div>`
      )
      .join("");

    // Battery
    if (snap.battery) {
      $("#batteryRow").classList.remove("hidden");
      $("#batteryVal").textContent = `${snap.battery.percent}% ${snap.battery.power_plugged ? "充電中" : "使用電池"}`;
    } else {
      $("#batteryRow").classList.add("hidden");
    }

    drawPerfChart();
  }

  function drawPerfChart() {
    const canvas = $("#perfChart");
    if (!canvas || !canvas.offsetParent) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (w <= 0 || h <= 0) return;

    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const gridColor = state.theme === "light" ? "rgba(60,60,67,0.1)" : "rgba(255,255,255,0.08)";
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    [25, 50, 75].forEach((pct) => {
      const y = h - (pct / 100) * h;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    });

    const pts = state.history;
    if (pts.length < 2) return;

    const plotLine = (key, rgb, fillAlpha) => {
      ctx.beginPath();
      pts.forEach((p, idx) => {
        const x = (idx / Math.max(pts.length - 1, 1)) * w;
        const y = h - (Math.min(100, Math.max(0, p[key] || 0)) / 100) * (h - 10) - 5;
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = `rgb(${rgb})`;
      ctx.lineWidth = 2.2;
      ctx.lineJoin = "round";
      ctx.stroke();

      if (fillAlpha > 0) {
        ctx.lineTo(w, h);
        ctx.lineTo(0, h);
        ctx.closePath();
        const grad = ctx.createLinearGradient(0, 0, 0, h);
        grad.addColorStop(0, `rgba(${rgb}, ${fillAlpha})`);
        grad.addColorStop(1, `rgba(${rgb}, 0)`);
        ctx.fillStyle = grad;
        ctx.fill();
      }
    };

    plotLine("gpu", "48, 209, 88", 0.12);
    plotLine("ram", "94, 92, 230", 0.14);
    plotLine("cpu", "10, 132, 255", 0.24);
  }

  // ---------- Floating iOS Tab Bar Navigation ----------
  $$(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      if (state.activeTab !== tab) playTaptic("tap");
      state.activeTab = tab;
      $$(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));

      if (tab === "overview") setTimeout(drawPerfChart, 50);
      if (tab === "usage") loadUsageData();
      if (tab === "files" && state.currentPath === null) loadFiles(null);
      if (tab === "remote") {
        if (!$("#screenStage img")) captureScreenOnce();
      } else {
        stopAutoScreen();
      }
      if (tab === "settings") {
        loadUpdaterStatus();
        loadTunnelStatus();
        loadWolInfo();
      }
    });
  });

  // ---------- TAB 2: Screen Time & Processes ----------
  $$("[data-usage-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      playTaptic("tap");
      state.usageView = btn.dataset.usageView;
      $$("[data-usage-view]").forEach((b) => b.classList.toggle("active", b === btn));
      $("#usageScreenTimeView").classList.toggle("hidden", state.usageView !== "screentime");
      $("#usageProcessesView").classList.toggle("hidden", state.usageView !== "processes");
      loadUsageData();
    });
  });

  $$(".proc-sort-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      playTaptic("tap");
      state.procSort = btn.dataset.sort;
      loadProcesses();
    });
  });

  $("#refreshUsageBtn").addEventListener("click", () => {
    playTaptic("tap");
    const svg = $("#refreshUsageBtn svg");
    svg.classList.remove("spin-once");
    void svg.offsetWidth;
    svg.classList.add("spin-once");
    loadUsageData();
  });

  async function loadUsageData() {
    if (state.usageView === "screentime") await loadDailyUsage();
    else await loadProcesses();
  }

  async function loadDailyUsage() {
    try {
      const data = await apiFetch("/api/usage/daily");
      $("#todayActiveTime").textContent = formatDuration(data.active_seconds);
      $("#todayIdleTime").textContent = formatDuration(data.idle_seconds);
      $("#todayDateLabel").textContent = `日期：${data.day}`;

      const trend = data.trend_7d || [];
      const maxSec = Math.max(60, ...trend.map((d) => d.active_seconds));
      $("#trendBars").innerHTML = trend
        .map((d) => {
          const pct = Math.max(6, Math.round((d.active_seconds / maxSec) * 100));
          const valLbl = d.active_seconds >= 3600 ? (d.active_seconds / 3600).toFixed(1) + "h" : Math.round(d.active_seconds / 60) + "m";
          return `
          <div class="trend-col" title="${d.day}: ${formatDuration(d.active_seconds)}">
            <div style="font-size:10px; font-weight:600; color:var(--text-secondary);">${valLbl}</div>
            <div class="trend-bar" style="height:${pct}%"></div>
            <div class="trend-label">${d.label}</div>
          </div>`;
        })
        .join("");

      const apps = data.apps || [];
      if (!apps.length) {
        $("#appUsageList").innerHTML = `<div style="text-align:center; color:var(--text-tertiary); padding:18px; font-size:13px;">正在背景統計中，使用電腦片刻後將顯示各軟體時長</div>`;
        return;
      }

      $("#appUsageList").innerHTML = apps
        .map(
          (a) => `
        <div class="row-item" style="display:block;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
            <strong style="font-size:13.5px;">${escapeHtml(a.display_name)}</strong>
            <span style="font-size:12.5px; color:var(--blue); font-weight:700;">${formatDuration(a.seconds)} · ${a.percent}%</span>
          </div>
          <div style="font-size:11.5px; color:var(--text-secondary); margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">
            ${escapeHtml(a.last_title || a.app_name)}
          </div>
          <div class="bar-track" style="height:5px; margin-top:6px;">
            <div class="bar-fill indigo" style="width:${Math.max(2, a.percent)}%"></div>
          </div>
        </div>`
        )
        .join("");
    } catch (e) {
      showToast(e.message, "error");
    }
  }

  async function loadProcesses() {
    try {
      const data = await apiFetch(`/api/system/processes?sort_by=${state.procSort}&limit=20`);
      const list = data.processes || [];
      $("#processList").innerHTML = list
        .map(
          (p) => `
        <div class="row-item">
          <div style="min-width:0; flex:1;">
            <div style="font-size:13.5px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${escapeHtml(p.name)}</div>
            <div style="font-size:11px; color:var(--text-secondary);">PID ${p.pid}</div>
          </div>
          <div style="text-align:right; font-size:12.5px;">
            <div style="color:var(--blue); font-weight:700;">${p.memory_mb >= 1024 ? (p.memory_mb / 1024).toFixed(2) + " GB" : Math.round(p.memory_mb) + " MB"}</div>
            <div style="color:var(--text-secondary); font-size:11px;">CPU ${p.cpu_percent}%</div>
          </div>
        </div>`
        )
        .join("");
    } catch (e) {
      showToast(e.message, "error");
    }
  }

  // ---------- TAB 3: AirDrop-Style Chunked File Upload & Browser ----------
  $("#pickMedia").addEventListener("change", (e) => handleFilesUpload(e.target.files, e.target));
  $("#pickAny").addEventListener("change", (e) => handleFilesUpload(e.target.files, e.target));

  const CHUNK_THRESHOLD = 10 * 1024 * 1024;
  const CHUNK_SIZE = 8 * 1024 * 1024;

  function xhrPostForm(url, formData, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.withCredentials = true;
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onProgress) onProgress(ev.loaded, ev.total);
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          try { resolve(JSON.parse(xhr.responseText)); } catch (_) { resolve({ ok: true }); }
        } else {
          let msg = `上傳失敗 (HTTP ${xhr.status})`;
          try { msg = JSON.parse(xhr.responseText).detail || msg; } catch (_) {}
          reject(new Error(msg));
        }
      };
      xhr.onerror = () => reject(new Error("網路連線中斷，請再試一次"));
      xhr.open("POST", authQuery(url));
      if (state.token) xhr.setRequestHeader("Authorization", `Bearer ${state.token}`);
      xhr.send(formData);
    });
  }

  async function handleFilesUpload(fileList, inputEl) {
    if (!fileList || fileList.length === 0) return;
    playTaptic("tap");
    const files = Array.from(fileList);
    const targetDir = ($("#uploadToCurrentDir").checked && state.currentPath) ? state.currentPath : "";

    const box = $("#uploadProgressBox");
    const statusTxt = $("#uploadStatusText");
    const pctTxt = $("#uploadPctText");
    const fill = $("#uploadBarFill");

    box.classList.remove("hidden", "done");
    fill.className = "bar-fill";
    fill.style.width = "0%";
    pctTxt.textContent = "0%";

    const totalBytesAll = files.reduce((acc, f) => acc + (f.size || 0), 0);
    let uploadedBefore = 0;
    const startedAt = Date.now();
    let savedFolderHint = "";
    let successCount = 0;

    const updateBar = (currentLoaded) => {
      const loadedAll = uploadedBefore + currentLoaded;
      const pct = totalBytesAll > 0 ? Math.min(100, Math.round((loadedAll / totalBytesAll) * 100)) : 50;
      const elapsed = Math.max((Date.now() - startedAt) / 1000, 0.2);
      const speed = loadedAll / elapsed;
      fill.style.width = `${pct}%`;
      pctTxt.textContent = `${pct}%`;
      statusTxt.textContent = `傳送中 (${successCount + 1}/${files.length}) · ${formatBytes(loadedAll)} / ${formatBytes(totalBytesAll)} (${formatSpeed(speed)})`;
    };

    try {
      for (const file of files) {
        if (file.size >= CHUNK_THRESHOLD) {
          const totalChunks = Math.ceil(file.size / CHUNK_SIZE);
          const uploadId = `${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
          for (let idx = 0; idx < totalChunks; idx++) {
            const start = idx * CHUNK_SIZE;
            const end = Math.min(file.size, start + CHUNK_SIZE);
            const blob = file.slice(start, end);
            const form = new FormData();
            form.append("chunk", blob, file.name);
            form.append("upload_id", uploadId);
            form.append("filename", file.name);
            form.append("chunk_index", String(idx));
            form.append("total_chunks", String(totalChunks));
            if (targetDir) form.append("target_dir", targetDir);
            const res = await xhrPostForm("/api/files/upload-chunk", form, (loaded) => {
              updateBar(start + loaded);
            });
            if (res && res.file && res.file.path) savedFolderHint = res.file.path;
          }
        } else {
          const form = new FormData();
          form.append("files", file, file.name);
          if (targetDir) form.append("target_dir", targetDir);
          const res = await xhrPostForm("/api/files/upload", form, (loaded) => {
            updateBar(loaded);
          });
          if (res && res.files && res.files[0]) savedFolderHint = res.files[0].path;
        }
        uploadedBefore += file.size || 0;
        successCount++;
      }

      playTaptic("success");
      box.classList.add("done");
      fill.className = "bar-fill green";
      fill.style.width = "100%";
      pctTxt.textContent = "完成";
      const dirName = savedFolderHint ? savedFolderHint.replace(/\\[^\\]+$/, "") : "預設傳入資料夾";
      statusTxt.textContent = `已傳送 ${successCount} 個檔案到：${dirName}`;
      showToast(`已傳送 ${successCount} 個檔案到電腦`, "success", 3200);
      loadFiles(targetDir || null);
      setTimeout(() => box.classList.add("hidden"), 5500);
    } catch (err) {
      playTaptic("error");
      statusTxt.textContent = err.message;
      showToast(err.message, "error", 3800);
    } finally {
      inputEl.value = "";
    }
  }

  // Shared Clipboard
  $("#btnReadClipboard").addEventListener("click", async () => {
    playTaptic("tap");
    try {
      const data = await apiFetch("/api/clipboard");
      $("#clipboardText").value = data.text || "";
      showToast(data.text ? "已讀取電腦剪貼簿" : "電腦剪貼簿目前為空", data.text ? "success" : "info");
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  $("#btnSendClipboard").addEventListener("click", async () => {
    const text = $("#clipboardText").value;
    if (!text) return showToast("請先輸入要傳送的文字", "warn");
    try {
      await apiFetch("/api/clipboard", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      playTaptic("success");
      showToast("已同步至電腦剪貼簿（可直接 Ctrl+V）", "success");
    } catch (e) {
      playTaptic("error");
      showToast(e.message, "error");
    }
  });

  $("#btnCopyLocalClipboard").addEventListener("click", async () => {
    const text = $("#clipboardText").value;
    if (!text) return showToast("內容是空的", "warn");
    try {
      await navigator.clipboard.writeText(text);
      playTaptic("success");
      showToast("已複製到 iPhone 剪貼簿", "success");
    } catch (_) {
      $("#clipboardText").select();
      document.execCommand("copy");
      playTaptic("success");
      showToast("已複製文字", "success");
    }
  });

  // Crisp SF Symbols for file categories
  function categorySvg(cat, size = 30) {
    const icons = {
      folder:   '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" fill="currentColor" fill-opacity="0.22"/>',
      image:    '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>',
      video:    '<rect x="2" y="4" width="20" height="16" rx="3"/><polygon points="10 9 16 12 10 15 10 9" fill="currentColor"/>',
      audio:    '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
      document: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
      archive:  '<path d="M21 8v13H3V8"/><path d="M1 3h22v5H1z"/><path d="M10 12h4"/>',
      other:    '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/>',
    };
    const colors = {
      folder: "var(--blue)",
      image: "var(--purple)",
      video: "var(--pink)",
      audio: "var(--orange)",
      document: "var(--cyan)",
      archive: "var(--green)",
      other: "var(--text-secondary)",
    };
    return `<svg class="sf" style="width:${size}px;height:${size}px;color:${colors[cat] || "var(--blue)"};" viewBox="0 0 24 24">${icons[cat] || icons.other}</svg>`;
  }

  async function loadFiles(path) {
    try {
      const url = path ? `/api/files/list?path=${encodeURIComponent(path)}` : "/api/files/list";
      const data = await apiFetch(url);
      state.currentPath = data.path;
      state.parentPath = data.parent;
      $("#currentPathText").textContent = data.path;
      $("#btnParentDir").disabled = !data.parent;

      $("#rootsScroll").innerHTML = (data.roots || [])
        .map(
          (r) =>
            `<button class="root-chip ${r.path === data.path ? "active" : ""}" data-path="${escapeHtml(r.path)}">${escapeHtml(r.name)}</button>`
        )
        .join("");

      $$(".root-chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          playTaptic("tap");
          loadFiles(chip.dataset.path);
        });
      });

      renderFileItems(data.items || []);
    } catch (e) {
      showToast(e.message, "error");
    }
  }

  function renderFileItems(items) {
    const container = $("#filesContainer");
    if (!items.length) {
      container.className = "";
      container.innerHTML = `<div style="text-align:center; color:var(--text-tertiary); padding:28px 10px; font-size:13px;">這個資料夾目前是空的</div>`;
      return;
    }

    if (state.fileViewMode === "grid") {
      container.className = "file-grid";
      container.innerHTML = items
        .map((item, i) => {
          const thumbHtml = item.can_thumb
            ? `<img loading="lazy" src="${authQuery(`/api/files/thumb?path=${encodeURIComponent(item.path)}`)}" alt="" />`
            : categorySvg(item.category, 32);
          const badge = item.category === "video" ? `<span class="file-badge">▶ 影片</span>` : "";
          return `
          <div class="file-tile" data-idx="${i}">
            <div class="file-thumb-box">${thumbHtml}${badge}</div>
            <div class="file-tile-name">${escapeHtml(item.name)}</div>
            <div class="file-tile-meta">${item.is_dir ? "資料夾" : formatBytes(item.size)}</div>
          </div>`;
        })
        .join("");
    } else {
      container.className = "file-list";
      container.innerHTML = items
        .map((item, i) => {
          const iconHtml = item.can_thumb
            ? `<img loading="lazy" src="${authQuery(`/api/files/thumb?path=${encodeURIComponent(item.path)}`)}" alt="" />`
            : categorySvg(item.category, 22);
          return `
          <div class="file-row" data-idx="${i}">
            <div class="file-row-icon">${iconHtml}</div>
            <div class="file-row-info">
              <div class="file-row-name">${escapeHtml(item.name)}</div>
              <div class="file-row-sub">${item.is_dir ? "資料夾" : formatBytes(item.size)}</div>
            </div>
            <svg class="sf" style="width:16px;height:16px;color:var(--text-tertiary);" viewBox="0 0 24 24"><polyline points="9 18 15 12 9 6"/></svg>
          </div>`;
        })
        .join("");
    }

    Array.from(container.children).forEach((el) => {
      el.addEventListener("click", () => {
        playTaptic("tap");
        const item = items[Number(el.dataset.idx)];
        if (item.is_dir) loadFiles(item.path);
        else openFileModal(item);
      });
    });
  }

  $("#btnParentDir").addEventListener("click", () => {
    playTaptic("tap");
    if (state.parentPath) loadFiles(state.parentPath);
  });

  $("#btnRefreshFiles").addEventListener("click", () => {
    playTaptic("tap");
    const svg = $("#btnRefreshFiles svg");
    svg.classList.remove("spin-once");
    void svg.offsetWidth;
    svg.classList.add("spin-once");
    loadFiles(state.currentPath);
  });

  $("#btnToggleView").addEventListener("click", () => {
    playTaptic("tap");
    state.fileViewMode = state.fileViewMode === "grid" ? "list" : "grid";
    $("#btnToggleView").textContent = state.fileViewMode === "grid" ? "格狀" : "清單";
    loadFiles(state.currentPath);
  });

  $("#btnNewFolder").addEventListener("click", async () => {
    playTaptic("tap");
    const name = prompt("請輸入新資料夾名稱：");
    if (!name || !name.trim()) return;
    try {
      await apiFetch("/api/files/mkdir", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ parent_dir: state.currentPath, name: name.trim() }),
      });
      playTaptic("success");
      showToast(`已建立資料夾「${name.trim()}」`, "success");
      loadFiles(state.currentPath);
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  // File Preview Lightbox
  function openFileModal(item) {
    state.currentModalFile = item;
    $("#modalFileName").textContent = item.name;
    const inlineUrl = authQuery(`/api/files/download?path=${encodeURIComponent(item.path)}&inline=true`);
    const dlUrl = authQuery(`/api/files/download?path=${encodeURIComponent(item.path)}`);

    const body = $("#modalBody");
    const hint = $("#modalHint");
    const shareBtn = $("#btnModalShare");
    if (item.category === "image") {
      body.innerHTML = `<img src="${inlineUrl}" alt="${escapeHtml(item.name)}" />`;
      hint.textContent = "長按圖片或點「存到相簿 / 分享」即可直接存入 iPhone 照片";
    } else if (item.category === "video") {
      body.innerHTML = `<video controls playsinline preload="metadata" src="${inlineUrl}"></video>`;
      hint.textContent = "點擊「存到相簿 / 分享」選擇「儲存影片」即可存入相簿";
    } else if (item.category === "audio") {
      body.innerHTML = `<div style="text-align:center;">${categorySvg("audio", 56)}<div style="margin-top:16px;"><audio controls src="${inlineUrl}"></audio></div></div>`;
      hint.textContent = "";
    } else {
      body.innerHTML = `<div style="text-align:center; padding:24px;">
        <div style="margin-bottom:14px;">${categorySvg(item.category, 56)}</div>
        <div style="font-size:15px; font-weight:700; margin-bottom:6px;">${escapeHtml(item.name)}</div>
        <div style="font-size:13px; color:rgba(255,255,255,0.65);">檔案大小：${formatBytes(item.size)}</div>
      </div>`;
      hint.textContent = "";
    }

    if (typeof navigator.share === "function" && item.size < 80 * 1024 * 1024) {
      shareBtn.classList.remove("hidden");
    } else {
      shareBtn.classList.add("hidden");
    }

    const dlBtn = $("#btnModalDownload");
    dlBtn.href = dlUrl;
    dlBtn.setAttribute("download", item.name);
    $("#fileModal").classList.remove("hidden");
  }

  $("#btnModalShare").addEventListener("click", async () => {
    playTaptic("tap");
    const item = state.currentModalFile;
    if (!item) return;
    const btn = $("#btnModalShare");
    btn.disabled = true;
    btn.textContent = "準備檔案中...";
    try {
      const url = authQuery(`/api/files/download?path=${encodeURIComponent(item.path)}`);
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error("讀取檔案失敗");
      const blob = await res.blob();
      const file = new File([blob], item.name, { type: item.mime || blob.type || "application/octet-stream" });
      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({ files: [file], title: item.name });
        playTaptic("success");
      } else {
        throw new Error("此瀏覽器不支援直接分享，請點右側下載或長按圖片");
      }
    } catch (e) {
      if (e.name !== "AbortError") showToast(e.message, "warn", 3500);
    } finally {
      btn.disabled = false;
      btn.textContent = "存到相簿 / 分享";
    }
  });

  function closeFileModal() {
    playTaptic("tap");
    $("#fileModal").classList.add("hidden");
    $("#modalBody").innerHTML = "";
    state.currentModalFile = null;
  }

  $("#btnCloseModal").addEventListener("click", closeFileModal);

  $("#btnModalDelete").addEventListener("click", async () => {
    if (!state.currentModalFile) return;
    if (!confirm(`確定要從電腦永久刪除「${state.currentModalFile.name}」嗎？`)) return;
    try {
      await apiFetch("/api/files/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: state.currentModalFile.path }),
      });
      playTaptic("success");
      showToast("已刪除檔案", "success");
      closeFileModal();
      loadFiles(state.currentPath);
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  // ---------- TAB 4: Live Screen Preview & iOS Control Center Deck ----------
  async function loadMonitors() {
    try {
      const data = await apiFetch("/api/screen/monitors");
      $("#isolatedDesktopWarn").classList.toggle("hidden", data.interactive_desktop !== false);
      const sel = $("#monitorSelect");
      sel.innerHTML = (data.monitors || [])
        .map(
          (m) =>
            `<option value="${m.id}" ${m.id === 1 ? "selected" : ""}>${escapeHtml(m.label)} (${m.width}×${m.height})</option>`
        )
        .join("");
    } catch (_) {}
  }

  let screenBusy = false;
  async function captureScreenOnce(silent = false) {
    if (screenBusy) return;
    screenBusy = true;
    try {
      const monId = $("#monitorSelect").value || "1";
      const [width, quality] = ($("#qualitySelect").value || "1280:68").split(":");
      const url = authQuery(`/api/screen/capture?monitor_id=${monId}&width=${width}&quality=${quality}&_t=${Date.now()}`);
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error("截圖失敗");
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const stage = $("#screenStage");
      const oldImg = stage.querySelector("img");
      if (oldImg && oldImg.src.startsWith("blob:")) URL.revokeObjectURL(oldImg.src);
      stage.innerHTML = `<img src="${objUrl}" alt="電腦即時畫面" />`;
      const now = new Date();
      $("#screenTimestamp").textContent = `更新於 ${now.toLocaleTimeString("zh-TW", { hour12: false })}`;
      if (!silent) playTaptic("tap");
    } catch (e) {
      showToast(e.message, "error");
    } finally {
      screenBusy = false;
    }
  }

  function stopAutoScreen() {
    if (state.autoScreenTimer) {
      clearInterval(state.autoScreenTimer);
      state.autoScreenTimer = null;
      $("#btnAutoScreen").textContent = "即時自動刷新";
      $("#btnAutoScreen").classList.remove("btn-emerald");
    }
  }

  $("#btnCaptureNow").addEventListener("click", () => captureScreenOnce(false));

  $("#btnAutoScreen").addEventListener("click", () => {
    playTaptic("tap");
    if (state.autoScreenTimer) {
      stopAutoScreen();
      showToast("已停止自動刷新畫面", "info", 1800);
    } else {
      captureScreenOnce(true);
      state.autoScreenTimer = setInterval(() => captureScreenOnce(true), 2000);
      $("#btnAutoScreen").textContent = "停止自動刷新";
      $("#btnAutoScreen").classList.add("btn-emerald");
      showToast("已開啟每 2 秒即時畫面預覽", "success", 2000);
    }
  });

  let shutdownCountdownTimer = null;
  function startShutdownCountdown(label) {
    let sec = 10;
    const bar = $("#shutdownCancelBar");
    const txt = $("#shutdownCountdownText");
    bar.classList.remove("hidden");
    txt.textContent = `${label}倒數 ${sec} 秒...`;
    clearInterval(shutdownCountdownTimer);
    shutdownCountdownTimer = setInterval(() => {
      sec--;
      if (sec <= 0) {
        clearInterval(shutdownCountdownTimer);
        txt.textContent = `正在執行${label}...`;
        setTimeout(() => bar.classList.add("hidden"), 3000);
      } else {
        txt.textContent = `${label}倒數 ${sec} 秒...`;
      }
    }, 1000);
  }

  function clearShutdownCountdown() {
    clearInterval(shutdownCountdownTimer);
    $("#shutdownCancelBar").classList.add("hidden");
  }

  $("#btnCancelShutdown").addEventListener("click", async () => {
    playTaptic("tap");
    try {
      const res = await apiFetch("/api/remote/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "cancel_shutdown" }),
      });
      clearShutdownCountdown();
      playTaptic(res.ok ? "success" : "warn");
      showToast(res.message, res.ok ? "success" : "warn", 2800);
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  $$(".remote-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const action = btn.dataset.action;
      const confirmMsg = btn.dataset.confirm;
      if (confirmMsg && !confirm(confirmMsg)) return;
      playTaptic("tap");
      const svgEl = btn.querySelector("svg");
      try {
        const res = await apiFetch("/api/remote/action", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, steps: Number(btn.dataset.steps || 1) }),
        });
        if (res.ok === false) {
          playTaptic("error");
          showToast(res.message || "操作未成功", "warn", 3800);
        } else {
          if (action === "shutdown") startShutdownCountdown("電腦關機");
          else if (action === "restart") startShutdownCountdown("重新開機");
          else if (action === "cancel_shutdown") clearShutdownCountdown();
          if (svgEl) showHudBurst(svgEl.outerHTML, btn.dataset.hud || res.message);
          showToast(res.message || "已執行指令", "success", 2400);
        }
      } catch (e) {
        playTaptic("error");
        showToast(e.message, "error");
      }
    });
  });

  // ---------- TAB 5: Update Center & Tunnel ----------
  async function loadUpdaterStatus() {
    try {
      const u = await apiFetch("/api/updater/status");
      $("#updateVersionBadge").textContent = `v${u.version} · Build ${u.build}`;
      $("#headerVersion").textContent = `v${u.version}`;
      $("#gitRemoteInput").value = u.git_remote || "";
      $("#changelogList").innerHTML = (u.changelog || [])
        .map(
          (c) => `
        <div class="changelog-item">
          <div class="changelog-ver">v${escapeHtml(c.version)} <span style="font-weight:400; color:var(--text-tertiary);">(${escapeHtml(c.date)})</span></div>
          <ul class="changelog-ul">
            ${(c.notes || []).map((n) => `<li>${escapeHtml(n)}</li>`).join("")}
          </ul>
        </div>`
        )
        .join("");
    } catch (_) {}
  }

  async function forceRefreshPwa() {
    try {
      if ("serviceWorker" in navigator && navigator.serviceWorker.controller) {
        navigator.serviceWorker.controller.postMessage({ type: "CLEAR_CACHE" });
      }
      if ("caches" in window) {
        const keys = await caches.keys();
        await Promise.all(keys.map((k) => caches.delete(k)));
      }
    } catch (_) {}
    location.reload();
  }

  $("#btnForcePwaRefresh").addEventListener("click", () => {
    playTaptic("tap");
    showToast("正在清除快取並同步最新版...", "info");
    setTimeout(forceRefreshPwa, 450);
  });

  $("#btnBumpBuild").addEventListener("click", async () => {
    playTaptic("tap");
    const note = prompt("輸入本次更新備註（可留空）：", "更新本地介面與功能");
    if (note === null) return;
    try {
      const res = await apiFetch("/api/updater/bump", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note }),
      });
      playTaptic("success");
      showToast(`已推送至 Build ${res.version.build}，正在刷新`, "success");
      setTimeout(forceRefreshPwa, 1000);
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  $("#btnSaveGitRemote").addEventListener("click", async () => {
    const url = $("#gitRemoteInput").value.trim();
    if (!url) return showToast("請輸入 Git 網址", "warn");
    try {
      await apiFetch("/api/updater/git-remote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ remote_url: url }),
      });
      playTaptic("success");
      showToast("已儲存 Git 遠端儲存庫", "success");
      loadUpdaterStatus();
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  $("#btnGitPull").addEventListener("click", async () => {
    playTaptic("tap");
    showToast("正在從 Git 檢查並拉取更新...", "info");
    try {
      const res = await apiFetch("/api/updater/pull", { method: "POST" });
      showToast(res.message, res.ok ? "success" : "warn", 4000);
      loadUpdaterStatus();
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  $("#btnRestartServer").addEventListener("click", async () => {
    if (!confirm("確定要重啟電腦端 AuraLink 伺服器嗎？約 3 秒後自動恢復連線。")) return;
    playTaptic("tap");
    try {
      await apiFetch("/api/updater/restart", { method: "POST" });
      showToast("伺服器重啟中，3 秒後自動重載...", "info", 3400);
      setTimeout(() => location.reload(), 3200);
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  async function loadTunnelStatus() {
    try {
      const t = await apiFetch("/api/tunnel/status");
      state.tunnelStatus = t.status;
      const badge = $("#tunnelStatusBadge");
      const urlBox = $("#tunnelUrlBox");
      const btn = $("#btnToggleTunnel");
      const copyBtn = $("#btnCopyTunnelUrl");

      if (t.status === "running" && t.public_url) {
        badge.textContent = "已連線";
        badge.style.color = "var(--green)";
        urlBox.classList.remove("hidden");
        $("#tunnelUrlInput").value = t.public_url;
        btn.textContent = "關閉遠端通道";
        btn.className = "btn btn-danger";
        copyBtn.classList.remove("hidden");
      } else if (t.status === "downloading" || t.status === "starting") {
        badge.textContent = t.status === "downloading" ? "下載元件中..." : "建立通道中...";
        badge.style.color = "var(--orange)";
        urlBox.classList.add("hidden");
        btn.textContent = "啟動中...";
        copyBtn.classList.add("hidden");
        setTimeout(loadTunnelStatus, 2000);
      } else {
        badge.textContent = t.error ? "發生錯誤" : "未開啟";
        badge.style.color = "var(--text-secondary)";
        urlBox.classList.add("hidden");
        btn.textContent = "開啟外出遠端連線";
        btn.className = "btn btn-primary";
        copyBtn.classList.add("hidden");
      }
    } catch (_) {}
  }

  $("#btnToggleTunnel").addEventListener("click", async () => {
    playTaptic("tap");
    try {
      if (state.tunnelStatus === "running" || state.tunnelStatus === "starting") {
        await apiFetch("/api/tunnel/stop", { method: "POST" });
        showToast("已關閉遠端連線通道", "info");
      } else {
        await apiFetch("/api/tunnel/start", { method: "POST" });
        showToast("正在啟動 Cloudflare 加密通道...", "info");
      }
      setTimeout(loadTunnelStatus, 800);
    } catch (e) {
      showToast(e.message, "error");
    }
  });

  $("#btnCopyTunnelUrl").addEventListener("click", async () => {
    const val = $("#tunnelUrlInput").value;
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      playTaptic("success");
      showToast("已複製外出遠端網址", "success");
    } catch (_) {
      $("#tunnelUrlInput").select();
      document.execCommand("copy");
      playTaptic("success");
      showToast("已複製網址", "success");
    }
  });

  async function loadWolInfo() {
    try {
      const w = await apiFetch("/api/system/wol");
      $("#wolMacText").textContent = w.primary_mac || "未偵測到實體網卡 MAC";
    } catch (_) {}
  }

  $("#btnCopyMac").addEventListener("click", async () => {
    const mac = $("#wolMacText").textContent;
    if (!mac || !mac.includes(":")) return showToast("無可用的 MAC 位址", "warn");
    try {
      await navigator.clipboard.writeText(mac);
      playTaptic("success");
      showToast("已複製電腦 MAC 位址", "success");
    } catch (_) {
      showToast(mac, "info");
    }
  });

  $("#btnLogout").addEventListener("click", async () => {
    if (!confirm("確定要登出此裝置嗎？下次連線需重新輸入 PIN 碼。")) return;
    playTaptic("tap");
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    handleUnauthorized();
  });

  boot();
})();
