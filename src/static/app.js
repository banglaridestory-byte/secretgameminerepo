const DEFAULT_SYMBOLS = ["XAUUSD","BTCUSD","GBPUSD","USDJPY","USDCAD","AUDUSD","NZDUSD","USDCHF","XAUUSD","ETHUSD","NAS100","US30","SPX500","XAGUSD","OILUSD"];

let currentHistory = [];

function $(id) { return document.getElementById(id); }

const VIEW_TITLES = {
  dashboard: "Market Analysis",
  automation: "Auto-Run Engine",
  performance: "Signal Performance",
  notifications: "Notification Log",
  history: "Analysis History",
  settings: "Settings"
};

function showView(name) {
  const views = Object.keys(VIEW_TITLES);
  views.forEach(v => {
    const panel = $("view-" + v);
    const nav = $("nav-" + v);
    if (panel) panel.style.display = v === name ? "block" : "none";
    if (nav) nav.classList.toggle("active", v === name);
  });
  const title = $("page-title");
  if (title) title.textContent = VIEW_TITLES[name] || "Market Analysis";
  if (name === "history") loadHistory();
  if (typeof window.onViewShown === "function") window.onViewShown(name);
}

function setStatus(state, text) {
  const dot = $("status-dot");
  const label = $("status-text");
  if (!dot || !label) return;
  dot.className = "status-dot " + (state || "");
  label.textContent = text;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function fmtTime(iso) {
  if (!iso) return "-";
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
  } catch (e) {
    return iso;
  }
}

async function loadSymbols() {
  let symbols = DEFAULT_SYMBOLS;
  try {
    const res = await fetch("/api/symbols");
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data.symbols) && data.symbols.length) symbols = data.symbols;
    }
  } catch (e) {
    // fallback to defaults
  }
  const list = $("symbol-list");
  const chips = $("symbol-chips");
  if (list) {
    list.innerHTML = symbols.map(s => `<option value="${escapeHtml(s)}"></option>`).join("");
  }
  if (chips) {
    chips.innerHTML = symbols.slice(0, 10).map(s =>
      `<button type="button" class="chip" data-symbol="${escapeHtml(s)}" onclick="selectSymbol('${escapeHtml(s)}')">${escapeHtml(s)}</button>`
    ).join("");
  }
}

function selectSymbol(symbol) {
  const input = $("symbol-input");
  if (input) input.value = symbol;
  document.querySelectorAll(".chip").forEach(ch => {
    ch.classList.toggle("active", ch.getAttribute("data-symbol") === symbol);
  });
}

function getSymbol() {
  const input = $("symbol-input");
  return (input ? input.value : "").trim().toUpperCase();
}

function showError(msg) {
  const el = $("run-error");
  if (!el) return;
  el.textContent = msg;
  el.style.display = msg ? "block" : "none";
}

function setLoading(loading) {
  const btn = $("run-btn");
  const empty = $("result-empty");
  const loadingEl = $("result-loading");
  const content = $("result-content");
  if (btn) {
    btn.disabled = loading;
    btn.innerHTML = loading
      ? '<span class="spinner" style="width:16px;height:16px;border-width:2px;margin:0;"></span><span>Analyzing...</span>'
      : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M5 12h14M13 6l6 6-6 6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg><span>Run Analysis</span>';
  }
  if (loading) {
    if (empty) empty.style.display = "none";
    if (content) content.style.display = "none";
    if (loadingEl) loadingEl.style.display = "block";
  } else {
    if (loadingEl) loadingEl.style.display = "none";
  }
}

function biasBadgeClass(bias) {
  const b = String(bias || "").toLowerCase();
  if (b.includes("bull")) return "bullish";
  if (b.includes("bear")) return "bearish";
  return "neutral";
}

function renderList(id, items, emptyText) {
  const el = $(id);
  if (!el) return;
  const arr = Array.isArray(items) ? items.filter(x => String(x).trim() !== "") : [];
  if (!arr.length) {
    el.innerHTML = `<li>${escapeHtml(emptyText || "N/A")}</li>`;
    return;
  }
  el.innerHTML = arr.map(x => `<li>${escapeHtml(String(x))}</li>`).join("");
}

function renderResult(payload) {
  const analysis = payload.analysis || {};
  const setup = analysis.setup || {};
  const tf = analysis.timeframe_summary || {};
  const levels = Array.isArray(analysis.key_levels) ? analysis.key_levels : [];
  const tps = Array.isArray(setup.take_profit) ? setup.take_profit : (setup.take_profit ? [setup.take_profit] : []);

  $("result-empty").style.display = "none";
  $("result-loading").style.display = "none";
  $("result-content").style.display = "block";

  $("r-symbol").textContent = analysis.symbol || "-";
  const bias = analysis.bias || "Neutral";
  const biasEl = $("r-bias");
  biasEl.textContent = bias;
  biasEl.className = "badge " + biasBadgeClass(bias);
  $("r-direction").textContent = setup.direction || "-";
  $("r-confidence").textContent = analysis.confidence || "-";
  $("r-rr").textContent = setup.risk_reward || "-";

  $("r-setup").textContent = setup.name || "-";
  $("r-entry").textContent = setup.entry_zone || "-";
  $("r-sl").textContent = setup.stop_loss || "-";
  $("r-tp").textContent = tps.length ? tps.join("  |  ") : "-";
  $("r-invalidation").textContent = setup.invalidation || "-";

  // Timeframes
  const tfList = $("r-tf-list");
  const tfOrder = ["D1", "H4", "H1", "M15", "M5", "M3"];
  tfList.innerHTML = tfOrder.map(k => `
    <div class="tf-row">
      <span class="tf-badge">${k}</span>
      <span class="tf-text">${escapeHtml(tf[k] || "N/A")}</span>
    </div>
  `).join("");

  // Levels
  const levelsEl = $("r-levels");
  if (!levels.length) {
    levelsEl.innerHTML = '<div class="level-item"><div class="level-note">No key levels returned.</div></div>';
  } else {
    levelsEl.innerHTML = levels.map(lvl => `
      <div class="level-item">
        <div class="level-top">
          <span class="level-type">${escapeHtml(lvl.type || "Level")}</span>
          <span class="level-tf">${escapeHtml(lvl.timeframe || "")}</span>
          <span class="level-price">${escapeHtml(lvl.price || "")}</span>
        </div>
        <div class="level-note">${escapeHtml(lvl.note || "")}</div>
      </div>
    `).join("");
  }

  renderList("r-notes", analysis.execution_notes, "No execution notes.");
  renderList("r-risks", analysis.risks, "No specific risks noted.");
  $("r-summary").textContent = analysis.summary || "No summary.";
  $("r-trigger").textContent = setup.entry_trigger || "N/A";

  // Independent second-pass verification
  const verification = analysis.verification || {};
  const verifyEl = $("r-verification");
  if (verifyEl) {
    const status = String(verification.status || "UNAVAILABLE").toUpperCase();
    verifyEl.textContent = `${status} · ${Number(verification.confidence_pct || 0)}% reviewer confidence · ${verification.summary || "No verification summary returned."}`;
  }
  renderList("r-verification-issues", verification.issues, "No verification issues reported.");

  // Meta
  const meta = $("result-meta");
  const parts = [];
  if (payload.created_at) parts.push("Saved: " + fmtTime(payload.created_at));
  const snap = payload.snapshot_meta || {};
  if (snap.ok) parts.push("Twelve Data: connected");
  else parts.push("Twelve Data: unavailable");
  if (snap.error) parts.push("Data warning: " + snap.error);
  meta.innerHTML = parts.map(p => `<div>${escapeHtml(p)}</div>`).join("");

  const sub = $("result-sub");
  sub.textContent = `${analysis.symbol || "Symbol"} · ${bias} · ${setup.direction || "No direction"}${setup.name ? " · " + setup.name : ""}`;
}

async function runAnalysis() {
  const symbol = getSymbol();
  if (!symbol) {
    showError("Please enter a trading symbol (e.g. XAUUSD).");
    return;
  }
  showError("");
  setLoading(true);
  setStatus("busy", "Analyzing " + symbol + "...");
  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol })
    });
    const raw = await res.text();
    let data = {};
    try { data = raw ? JSON.parse(raw) : {}; } catch (e) { data = { _raw: raw }; }
    if (!res.ok) {
      const msg = (data && (data.detail || data.message))
        || (data && data._raw && data._raw.replace(/<[^>]*>/g, '').trim().slice(0, 400))
        || ("Request failed (" + res.status + ")");
      throw new Error(String(msg));
    }
    renderResult(data);
    setStatus("ok", "Analysis complete");
    // refresh history in background if visible
    if ($("view-history").style.display !== "none") loadHistory();
  } catch (err) {
    console.error(err);
    showError(err.message || "Analysis failed.");
    setStatus("err", "Analysis failed");
    $("result-loading").style.display = "none";
    // keep previous content visible if any, else show empty
    if ($("result-content").style.display === "none") {
      $("result-empty").style.display = "block";
    }
  } finally {
    setLoading(false);
  }
}

async function loadHistory() {
  const body = $("history-body");
  if (!body) return;
  body.innerHTML = '<tr><td colspan="8" class="table-empty">Loading...</td></tr>';
  try {
    const res = await fetch("/api/analyses?limit=100");
    if (!res.ok) throw new Error("Failed to load history");
    const data = await res.json();
    currentHistory = Array.isArray(data.items) ? data.items : [];
    renderHistory(currentHistory);
  } catch (e) {
    body.innerHTML = `<tr><td colspan="8" class="table-empty">Could not load history: ${escapeHtml(e.message)}</td></tr>`;
  }
}

function renderHistory(items) {
  const body = $("history-body");
  if (!body) return;
  if (!items.length) {
    body.innerHTML = '<tr><td colspan="8" class="table-empty">No analyses yet. Run your first analysis from the Dashboard.</td></tr>';
    return;
  }
  body.innerHTML = items.map(item => {
    const bias = item.bias || "Neutral";
    const cls = biasBadgeClass(bias);
    return `
      <tr onclick="openAnalysis(${Number(item.id)})">
        <td class="td-muted">${escapeHtml(fmtTime(item.created_at))}</td>
        <td class="td-symbol">${escapeHtml(item.symbol || "")}</td>
        <td><span class="pill ${cls}">${escapeHtml(bias)}</span></td>
        <td class="td-mono">${escapeHtml(item.entry || "-")}</td>
        <td class="td-mono" style="color:#ffb0b0;">${escapeHtml(item.stop_loss || "-")}</td>
        <td class="td-mono" style="color:#8ee8c8;">${escapeHtml(item.take_profit || "-")}</td>
        <td>${escapeHtml(item.confidence || "-")}</td>
        <td class="td-muted">${escapeHtml(item.created_by || "-")}</td>
      </tr>
    `;
  }).join("");
}

function filterHistory() {
  const q = ($("history-filter").value || "").trim().toUpperCase();
  if (!q) { renderHistory(currentHistory); return; }
  renderHistory(currentHistory.filter(i => String(i.symbol || "").toUpperCase().includes(q)));
}

async function openAnalysis(id) {
  const modal = $("modal");
  const body = $("modal-body");
  const title = $("modal-title");
  const kicker = $("modal-kicker");
  modal.style.display = "flex";
  title.textContent = "Loading...";
  kicker.textContent = "Analysis";
  body.innerHTML = '<div class="loading-state"><div class="spinner"></div><p class="loading-title">Loading analysis...</p></div>';
  try {
    const res = await fetch("/api/analyses/" + id);
    if (!res.ok) throw new Error("Not found");
    const item = await res.json();
    const a = item.analysis || {};
    const setup = a.setup || {};
    const tf = a.timeframe_summary || {};
    const levels = Array.isArray(a.key_levels) ? a.key_levels : [];
    const tps = Array.isArray(setup.take_profit) ? setup.take_profit : (setup.take_profit ? [setup.take_profit] : []);
    const notes = Array.isArray(a.execution_notes) ? a.execution_notes : [];
    const risks = Array.isArray(a.risks) ? a.risks : [];

    title.textContent = (item.symbol || a.symbol || "Analysis") + " · " + (a.bias || item.bias || "");
    kicker.textContent = fmtTime(item.created_at);

    body.innerHTML = `
      <div class="summary-grid" style="margin-bottom:20px;">
        <div class="summary-card"><p class="summary-label">Symbol</p><p class="summary-value">${escapeHtml(item.symbol || a.symbol || "-")}</p></div>
        <div class="summary-card"><p class="summary-label">Bias</p><p class="summary-value"><span class="badge ${biasBadgeClass(a.bias || item.bias)}">${escapeHtml(a.bias || item.bias || "-")}</span></p></div>
        <div class="summary-card"><p class="summary-label">Direction</p><p class="summary-value">${escapeHtml(setup.direction || "-")}</p></div>
        <div class="summary-card"><p class="summary-label">Confidence</p><p class="summary-value">${escapeHtml(a.confidence || item.confidence || "-")}</p></div>
        <div class="summary-card"><p class="summary-label">R:R</p><p class="summary-value">${escapeHtml(setup.risk_reward || "-")}</p></div>
      </div>

      <div class="levels-table-wrap" style="margin-bottom:20px;">
        <table class="levels-table">
          <thead><tr><th>Setup</th><th>Entry</th><th>Stop Loss</th><th>Take Profit</th><th>Invalidation</th></tr></thead>
          <tbody><tr>
            <td>${escapeHtml(setup.name || "-")}</td>
            <td class="mono">${escapeHtml(setup.entry_zone || item.entry || "-")}</td>
            <td class="mono sl">${escapeHtml(setup.stop_loss || item.stop_loss || "-")}</td>
            <td class="mono tp">${escapeHtml(tps.length ? tps.join(" | ") : (item.take_profit || "-"))}</td>
            <td>${escapeHtml(setup.invalidation || "-")}</td>
          </tr></tbody>
        </table>
      </div>

      <div class="modal-grid">
        <div class="detail-card">
          <h3>Timeframe Breakdown</h3>
          <div class="tf-list">
            ${["D1","H4","H1","M15","M5","M3"].map(k => `
              <div class="tf-row"><span class="tf-badge">${k}</span><span class="tf-text">${escapeHtml(tf[k] || "N/A")}</span></div>
            `).join("")}
          </div>
        </div>
        <div class="detail-card">
          <h3>Key Levels</h3>
          <div class="levels-list">
            ${levels.length ? levels.map(lvl => `
              <div class="level-item">
                <div class="level-top">
                  <span class="level-type">${escapeHtml(lvl.type || "Level")}</span>
                  <span class="level-tf">${escapeHtml(lvl.timeframe || "")}</span>
                  <span class="level-price">${escapeHtml(lvl.price || "")}</span>
                </div>
                <div class="level-note">${escapeHtml(lvl.note || "")}</div>
              </div>
            `).join("") : '<div class="level-note">No levels.</div>'}
          </div>
        </div>
      </div>

      <div class="modal-grid" style="margin-top:16px;">
        <div class="detail-card"><h3>Execution Notes</h3><ul class="bullet-list">${(notes.length?notes:["N/A"]).map(n=>`<li>${escapeHtml(String(n))}</li>`).join("")}</ul></div>
        <div class="detail-card"><h3>Risks</h3><ul class="bullet-list muted">${(risks.length?risks:["N/A"]).map(n=>`<li>${escapeHtml(String(n))}</li>`).join("")}</ul></div>
      </div>

      <div class="detail-card" style="margin-top:16px;">
        <h3>Summary</h3>
        <p class="summary-text">${escapeHtml(a.summary || "")}</p>
        <p class="trigger-line"><span class="trigger-label">Entry Trigger:</span> ${escapeHtml(setup.entry_trigger || "N/A")}</p>
      </div>

      <div class="modal-section" style="margin-top:20px;">
        <h3>Full Report (Markdown)</h3>
        <pre class="modal-pre">${escapeHtml(item.analysis_markdown || "")}</pre>
      </div>
    `;
  } catch (e) {
    body.innerHTML = `<div class="alert alert-error">Failed to load analysis: ${escapeHtml(e.message)}</div>`;
  }
}

function closeModal(event) {
  if (event && event.target && event.target.id === "modal") {
    $("modal").style.display = "none";
  }
}
function closeModalBtn() { $("modal").style.display = "none"; }

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeModalBtn();
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    const active = document.activeElement;
    if (active && active.id === "symbol-input") runAnalysis();
  }
});

document.addEventListener("DOMContentLoaded", () => {
  loadSymbols();
  const input = $("symbol-input");
  if (input) {
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); runAnalysis(); }
    });
    input.addEventListener("input", () => {
      const v = getSymbol();
      document.querySelectorAll(".chip").forEach(ch => ch.classList.toggle("active", ch.getAttribute("data-symbol") === v));
    });
  }
  // default symbol
  selectSymbol("XAUUSD");
  setStatus("", "Ready");
});
