/* Advanced features: automation, Telegram, MongoDB, signal tracking, analytics. */

let settingsCache = {};
let currentSignals = [];

function advMessage(id, text, kind) {
  const el = $(id);
  if (!el) return;
  el.textContent = text;
  el.className = "adv-note" + (kind ? " " + kind : "");
}

function setPill(pillId, textId, text, state) {
  const pill = $(pillId);
  const label = $(textId);
  if (pill) pill.className = "status-pill " + (state || "");
  if (label) label.textContent = text;
}

window.onViewShown = function (name) {
  if (name === "automation") { loadSettings(); loadSchedulerStatus(); }
  if (name === "performance") loadPerformance();
  if (name === "notifications") loadNotifications();
  if (name === "settings") loadSettings();
};

async function loadSettings() {
  try {
    const res = await fetch("/api/settings");
    if (!res.ok) throw new Error("Could not load settings");
    const data = await res.json();
    settingsCache = data.settings || {};
    const s = settingsCache;

    const autoEnabled = $("auto-enabled");
    if (autoEnabled) autoEnabled.checked = !!s.auto_run_enabled;
    const interval = $("auto-interval");
    if (interval) interval.value = String(s.auto_interval_minutes || 3);
    const notifyEnabled = $("notify-enabled");
    if (notifyEnabled) notifyEnabled.checked = !!s.notify_enabled;
    const chat = $("telegram-chat");
    if (chat) chat.value = s.telegram_chat_id || "";
    const token = $("telegram-token");
    if (token) {
      token.value = "";
      token.placeholder = s.telegram_bot_token_set ? "Saved token — leave blank to keep" : "Paste bot token";
    }
    const mode = $("notify-mode");
    if (mode) mode.value = s.notify_mode || "signals";
    const conf = $("notify-confidence");
    if (conf) conf.value = s.notify_min_confidence || "Low";

    setPill("telegram-state-pill", "telegram-state-text",
      s.telegram_configured ? (s.notify_enabled ? "Alerts on" : "Configured") : "Not configured",
      s.telegram_configured ? "ok" : "");

    const dbInfo = data.database || {};
    const mongo = dbInfo.mongo || {};
    const backend = $("db-backend");
    if (backend) backend.textContent = dbInfo.backend || "-";
    const masked = $("db-uri-masked");
    if (masked) masked.textContent = dbInfo.uri_masked || "Not configured";
    setPill("db-state-pill", "db-state-text",
      dbInfo.backend === "mongodb" ? (mongo.ok ? "Atlas connected" : "Atlas unreachable") : "Local SQLite",
      dbInfo.backend === "mongodb" ? (mongo.ok ? "ok" : "err") : "busy");

    renderWatchlist();
    return s;
  } catch (err) {
    advMessage("settings-message", err.message, "error");
    return {};
  }
}

async function saveAllSettings() {
  const payload = {
    auto_run_enabled: !!($("auto-enabled") && $("auto-enabled").checked),
    auto_interval_minutes: parseInt(($("auto-interval") || {}).value || "3", 10),
    auto_symbols: settingsCache.auto_symbols || [],
    notify_enabled: !!($("notify-enabled") && $("notify-enabled").checked),
    telegram_bot_token: (($("telegram-token") || {}).value || "").trim() || "__KEEP__",
    telegram_chat_id: (($("telegram-chat") || {}).value || "").trim() || "__KEEP__",
    notify_mode: ($("notify-mode") || {}).value || "signals",
    notify_min_confidence: ($("notify-confidence") || {}).value || "Low"
  };
  try {
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Save failed");
    settingsCache = data.settings || settingsCache;
    advMessage("settings-message", "Settings saved successfully.", "ok");
    advMessage("auto-state-info", "Schedule saved. The engine will pick it up on the next tick.", "ok");
    await loadSettings();
    await loadSchedulerStatus();
  } catch (err) {
    advMessage("settings-message", err.message, "error");
  }
}

function renderWatchlist() {
  const list = $("watch-list");
  if (!list) return;
  const symbols = settingsCache.auto_symbols || [];
  const count = $("watch-count");
  if (count) count.textContent = "(" + symbols.length + ")";
  if (!symbols.length) {
    list.innerHTML = '<div class="level-note">No symbols yet. Add one above.</div>';
    return;
  }
  list.innerHTML = symbols.map(sym => `
    <div class="watch-item">
      <span class="watch-sym">${escapeHtml(sym)}</span>
      <button type="button" class="watch-remove" title="Remove" onclick="removeWatchSymbol('${escapeHtml(sym)}')">&times;</button>
    </div>`).join("");
}

async function addWatchSymbol() {
  const input = $("watch-symbol");
  const symbol = ((input && input.value) || "").trim().toUpperCase();
  if (!symbol) return;
  try {
    const res = await fetch("/api/watchlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not add symbol");
    settingsCache.auto_symbols = data.symbols || [];
    if (input) input.value = "";
    renderWatchlist();
  } catch (err) {
    advMessage("settings-message", err.message, "error");
  }
}

async function removeWatchSymbol(symbol) {
  try {
    const res = await fetch("/api/watchlist", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol })
    });
    const data = await res.json();
    settingsCache.auto_symbols = data.symbols || [];
    renderWatchlist();
  } catch (err) {
    advMessage("settings-message", err.message, "error");
  }
}

async function loadSchedulerStatus() {
  try {
    const res = await fetch("/api/scheduler/status");
    if (!res.ok) throw new Error("Could not load scheduler status");
    const data = await res.json();
    const state = data.state || {};
    setPill("auto-state-pill", "auto-state-text",
      data.enabled ? (state.status === "running" ? "Running" : "Active · " + data.interval_minutes + "m") : "Disabled",
      data.enabled ? "ok" : "");
    const info = $("auto-state-info");
    if (info) {
      const parts = [
        "Enabled: " + (data.enabled ? "yes" : "no"),
        "Interval: " + data.interval_minutes + " min",
        "Last run: " + fmtTime(state.last_run_at),
        "Last finished: " + fmtTime(state.last_finished_at),
        "Runs: " + (state.runs_total || 0),
        "Errors: " + (state.errors_total || 0)
      ];
      if (state.last_error) parts.push("Last error: " + state.last_error);
      info.textContent = parts.join(" · ");
      info.className = "adv-note";
    }
  } catch (err) {
    advMessage("auto-state-info", err.message, "error");
  }
}

async function runSchedulerNow() {
  setStatus("busy", "Running auto cycle...");
  try {
    const res = await fetch("/api/scheduler/run-now", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbols: settingsCache.auto_symbols || [] })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Auto run failed");
    const detail = "Ran " + data.succeeded + " symbol(s), " + data.failed + " failure(s).";
    advMessage("auto-state-info", detail, data.failed ? "error" : "ok");
    setStatus(data.failed ? "err" : "ok", detail);
    await loadSchedulerStatus();
  } catch (err) {
    setStatus("err", "Auto run failed");
    advMessage("auto-state-info", err.message, "error");
  }
}

async function connectDatabase() {
  const uri = (($("db-uri-input") || {}).value || "").trim();
  if (!uri) { advMessage("db-message", "Paste a MongoDB SRV URI first.", "error"); return; }
  advMessage("db-message", "Testing connection...", "");
  try {
    const res = await fetch("/api/settings/database", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uri })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Connection failed");
    if ($("db-uri-input")) $("db-uri-input").value = "";
    advMessage("db-message", "MongoDB Atlas connected. All new data will be stored online.", "ok");
    await loadSettings();
  } catch (err) {
    advMessage("db-message", err.message, "error");
  }
}

async function clearDatabaseUri() {
  try {
    const res = await fetch("/api/settings/database", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uri: "" })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not clear URI");
    advMessage("db-message", "Using local SQLite. Set MONGODB_URI in Vercel to restore cloud storage.", "ok");
    await loadSettings();
  } catch (err) {
    advMessage("db-message", err.message, "error");
  }
}

async function testTelegram() {
  advMessage("settings-message", "Sending test message...", "");
  try {
    const res = await fetch("/api/settings/test-telegram", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bot_token: (($("telegram-token") || {}).value || "").trim() || "__KEEP__",
        chat_id: (($("telegram-chat") || {}).value || "").trim() || "__KEEP__"
      })
    });
    const data = await res.json();
    advMessage("settings-message", data.ok ? "Test message delivered to Telegram." : (data.detail || "Test failed"), data.ok ? "ok" : "error");
  } catch (err) {
    advMessage("settings-message", err.message, "error");
  }
}

function renderCards(stats) {
  const cards = [
    ["Total signals", stats.total || 0, ""],
    ["Resolved", stats.resolved || 0, ""],
    ["Win rate", (stats.win_rate || 0) + "%", "tp"],
    ["Cumulative R", (stats.cumulative_r || 0) + "R", (stats.cumulative_r || 0) >= 0 ? "tp" : "sl"],
    ["Average R", (stats.avg_r || 0) + "R", ""]
  ];
  const el = $("perf-cards");
  if (!el) return;
  el.innerHTML = cards.map(c => `
    <div class="summary-card"><p class="summary-label">${c[0]}</p><p class="summary-value ${c[2]}">${escapeHtml(c[1])}</p></div>`).join("");
}

function renderBars(counts) {
  const el = $("perf-symbol-bars");
  if (!el) return;
  const entries = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) { el.innerHTML = '<div class="level-note">No signals yet.</div>'; return; }
  const max = Math.max(...entries.map(e => e[1]), 1);
  el.innerHTML = entries.map(e => `
    <div class="bar-row">
      <span class="bar-label">${escapeHtml(e[0])}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round(100 * e[1] / max)}%"></div></div>
      <span class="bar-value">${e[1]}</span>
    </div>`).join("");
}

function renderBreakdown(stats) {
  const el = $("perf-breakdown");
  if (!el) return;
  const groups = [
    ["Direction", stats.by_direction || {}],
    ["Status", stats.by_status || {}],
    ["Source", stats.by_source || {}]
  ];
  el.innerHTML = groups.map(g => `
    <div class="breakdown-group">
      <h4>${g[0]}</h4>
      <div class="chip-row">${Object.entries(g[1]).map(e => `<span class="mini-pill">${escapeHtml(e[0])} · ${e[1]}</span>`).join("") || '<span class="mini-pill">none</span>'}</div>
    </div>`).join("");
}

async function loadPerformance() {
  try {
    const [statsRes, signalsRes] = await Promise.all([
      fetch("/api/stats"),
      fetch("/api/signals?limit=200")
    ]);
    if (!statsRes.ok || !signalsRes.ok) throw new Error("Could not load performance data");
    const stats = await statsRes.json();
    currentSignals = (await signalsRes.json()).items || [];
    renderCards(stats);
    renderBars(stats.by_symbol);
    renderBreakdown(stats);
    renderSignalTable();
  } catch (err) {
    const body = $("perf-signals-body");
    if (body) body.innerHTML = `<tr><td colspan="9" class="table-empty">${escapeHtml(err.message)}</td></tr>`;
  }
}

function renderSignalTable() {
  const body = $("perf-signals-body");
  if (!body) return;
  if (!currentSignals.length) {
    body.innerHTML = '<tr><td colspan="9" class="table-empty">No signals recorded yet. Run an analysis or enable auto-run.</td></tr>';
    return;
  }
  body.innerHTML = currentSignals.map(s => {
    const status = String(s.status || "pending").toLowerCase();
    return `
      <tr>
        <td class="td-muted">#${Number(s.id)}</td>
        <td class="td-muted">${escapeHtml(fmtTime(s.created_at))}</td>
        <td class="td-symbol">${escapeHtml(s.symbol || "")}</td>
        <td><span class="pill ${status === "win" ? "bullish" : status === "loss" ? "bearish" : "neutral"}">${escapeHtml(s.direction || "-")}</span></td>
        <td>${escapeHtml(s.confidence || "-")}</td>
        <td class="td-mono">${escapeHtml(s.risk_reward || "-")}</td>
        <td>${escapeHtml(s.status || "pending")}</td>
        <td>
          <select id="outcome-${s.id}" class="adv-select compact">
            ${["pending", "win", "loss", "breakeven"].map(o => `<option value="${o}" ${o === status ? "selected" : ""}>${o}</option>`).join("")}
          </select>
          <input id="rr-${s.id}" class="rr-input" type="number" step="0.1" value="${Number(s.realized_r || 0)}" />
        </td>
        <td><button class="btn btn-ghost compact-btn" onclick="markOutcome(${Number(s.id)})">Save</button></td>
      </tr>`;
  }).join("");
}

async function markOutcome(id) {
  const status = ($("outcome-" + id) || {}).value || "pending";
  const realized_r = Number(($("rr-" + id) || {}).value || 0);
  try {
    const res = await fetch("/api/signals/" + id + "/outcome", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status, realized_r })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not save outcome");
    await loadPerformance();
    setStatus("ok", "Signal outcome saved");
  } catch (err) {
    setStatus("err", err.message);
  }
}

async function loadNotifications() {
  const body = $("notifications-body");
  if (!body) return;
  try {
    const res = await fetch("/api/notifications?limit=100");
    if (!res.ok) throw new Error("Could not load notification log");
    const items = (await res.json()).items || [];
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="5" class="table-empty">No notifications sent yet.</td></tr>';
      return;
    }
    body.innerHTML = items.map(n => `
      <tr>
        <td class="td-muted">${escapeHtml(fmtTime(n.sent_at))}</td>
        <td class="td-symbol">${escapeHtml(n.symbol || "-")}</td>
        <td><span class="pill ${n.ok ? "bullish" : "bearish"}">${n.ok ? "sent" : "failed/skipped"}</span></td>
        <td>${escapeHtml(n.detail || "-")}</td>
        <td class="td-muted">${escapeHtml(n.message_preview || "-")}</td>
      </tr>`).join("");
  } catch (err) {
    body.innerHTML = `<tr><td colspan="5" class="table-empty">${escapeHtml(err.message)}</td></tr>`;
  }
}

let schedulerPollTimer = null;

async function pollSchedulerOnce() {
  try {
    const res = await fetch("/api/scheduler/poll", { method: "POST" });
    if (res.ok && (await res.json()).ran) loadSchedulerStatus();
  } catch (err) {
    // Offline or transient failure: the next tick will retry.
  }
}

function startSchedulerPolling() {
  if (schedulerPollTimer) return;
  schedulerPollTimer = setInterval(() => {
    if (!document.hidden) pollSchedulerOnce();
  }, 60000);
}

document.addEventListener("DOMContentLoaded", () => {
  loadSettings();
  loadSchedulerStatus();
  startSchedulerPolling();
});
