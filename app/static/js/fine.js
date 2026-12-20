/* FinE AI front-end core: API client, formatting, safe DOM helpers, tables, charts, badges. No inline JS (strict CSP). */
(function () {
  "use strict";
  const csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
  const STATUS = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d" };
  const INK = "#191919", INK2 = "#666666", GRID = "#e7e7e7", AXIS = "#c2c2c2";

  // ------------------------------------------------------------------ DOM
  function el(tag, attrs, ...children) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k === "style") n.setAttribute("style", v);
      else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
      else if (k === "dataset") Object.assign(n.dataset, v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      n.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return n;
  }
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); return node; }
  function mount(node, ...children) { clear(node); children.flat().forEach((c) => c && node.appendChild(c)); return node; }

  // ------------------------------------------------------------------ formatting
  const DASH = "\u2014";
  const isNum = (v) => v !== null && v !== undefined && v !== "" && !Number.isNaN(Number(v));
  const fmt = {
    num: (v, d = 2) => isNum(v) ? Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }) : DASH,
    int: (v) => isNum(v) ? Math.round(Number(v)).toLocaleString("en-US") : DASH,
    pct: (v, d = 2) => isNum(v) ? (Number(v) * 100).toFixed(d) + "%" : DASH,
    spct: (v, d = 2) => isNum(v) ? (Number(v) >= 0 ? "+" : "") + (Number(v) * 100).toFixed(d) + "%" : DASH,
    money: (v, d = 0, ccy = "$") => isNum(v) ? (Number(v) < 0 ? "-" : "") + ccy + Math.abs(Number(v)).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }) : DASH,
    compact: (v) => isNum(v) ? Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(Number(v)) : DASH,
    price: (v) => !isNum(v) ? DASH : Math.abs(v) >= 1000 ? fmt.num(v, 2) : Math.abs(v) >= 1 ? fmt.num(v, 2) : fmt.num(v, 4),
    date: (v) => v ? String(v).slice(0, 10) : DASH,
    dt: (v) => v ? String(v).replace("T", " ").replace("Z", "").slice(0, 16) + " UTC" : DASH,
    bool: (v) => v === null || v === undefined ? DASH : v ? "yes" : "no",
    text: (v) => v === null || v === undefined || v === "" ? DASH : String(v),
  };
  function signed(v, f) {
    const t = (f || fmt.spct)(v);
    return el("span", { class: !isNum(v) ? "" : Number(v) >= 0 ? "pos" : "neg", text: t });
  }

  // ------------------------------------------------------------------ API
  class ApiErr extends Error { constructor(msg, status, code, details) { super(msg); this.status = status; this.code = code; this.details = details; } }
  async function api(method, url, body, opts) {
    const init = { method, credentials: "same-origin", headers: { Accept: "application/json", "X-CSRFToken": csrf } };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined && body !== null) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(url, init); } catch (e) { throw new ApiErr("Network error - is the FinE AI server running?", 0, "network"); }
    if (res.status === 401) { window.location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search); throw new ApiErr("Login required", 401, "unauthenticated"); }
    const ct = res.headers.get("Content-Type") || "";
    const payload = ct.includes("application/json") ? await res.json() : null;
    if (!res.ok) {
      const e = (payload && payload.error) || {};
      throw new ApiErr(e.message || ("Request failed (HTTP " + res.status + ")"), res.status, e.code, e.details);
    }
    return (opts && opts.raw) ? payload : payload ? payload.data : null;
  }
  const get = (u) => api("GET", u);
  const post = (u, b) => api("POST", u, b || {});
  async function task(url, body, onTick) {
    const start = await api("POST", url, body || {});
    if (start && start.status === "completed") return start.result;
    if (!start || !start.task_id) return start;
    for (;;) {
      await new Promise((r) => setTimeout(r, 1500));
      const t = await get("/api/v1/tasks/" + start.task_id);
      if (onTick) onTick(t);
      if (t.status === "completed") return t.result;
      if (t.status === "failed") throw new ApiErr(t.error || "Task failed", 500, t.code || "task_failed");
    }
  }

  // ------------------------------------------------------------------ feedback
  function toast(msg, kind) {
    let host = $(".toast-host");
    if (!host) { host = el("div", { class: "toast-host", role: "status", "aria-live": "polite" }); document.body.appendChild(host); }
    const t = el("div", { class: "toastf " + (kind || ""), text: msg });
    host.appendChild(t);
    setTimeout(() => t.remove(), kind === "err" ? 9000 : 4500);
  }
  function loading(node, text) { return mount(node, el("div", { class: "state" }, el("span", { class: "spinner-border", role: "status" }), " ", text || "Loading...")); }
  function empty(node, text) { return mount(node, el("div", { class: "state", text: text || "No data." })); }
  function fail(node, err) { return mount(node, el("div", { class: "state error", text: (err && err.message) || String(err) })); }
  async function guard(node, fn, loadingText) {
    if (node) loading(node, loadingText);
    try { return await fn(); } catch (e) { if (node) fail(node, e); else toast(e.message, "err"); return null; }
  }
  async function busy(btn, fn) {
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = "Working...";
    try { return await fn(); } catch (e) { toast(e.message, "err"); return null; } finally { btn.disabled = false; btn.textContent = label; }
  }

  // ------------------------------------------------------------------ badges
  const NATURE = { genuine_public: ["Genuine public data", "b-genuine"], synthetic: ["SYNTHETIC", "b-synthetic"],
    user_provided: ["User-provided", "b-user"], licensed_external: ["Licensed (your key)", "b-licensed"], demo_fixture: ["Demo fixture", "b-fixture"] };
  function nature(n) { const m = NATURE[n] || [n || "unknown", "b-neutral"]; return el("span", { class: "b " + m[1], text: m[0], title: "Data nature: " + (n || "unknown") }); }
  function badge(text, kind) { return el("span", { class: "b " + (kind || "b-neutral"), text: text }); }
  const PRI = { critical: "b-critical", high: "b-serious", medium: "b-warning", low: "b-neutral" };
  function priority(p) { return el("span", { class: "b " + (PRI[p] || "b-neutral") }, el("span", { class: "dot", style: "background:" + ({ critical: STATUS.critical, high: STATUS.serious, medium: STATUS.warning }[p] || "#9aa4b2") }), p || DASH); }
  function status(s) {
    const map = { new: "b-info", open: "b-info", in_review: "b-warning", in_progress: "b-warning", pending_information: "b-warning",
      escalated: "b-serious", closed: "b-neutral", success: "b-good", completed: "b-good", failed: "b-critical", partial: "b-warning",
      running: "b-info", skipped: "b-neutral", healthy: "b-good", active: "b-good", archived: "b-neutral",
      potential_match: "b-serious", no_potential_match: "b-neutral", screening_error: "b-critical", source_unavailable: "b-critical",
      unresolved: "b-warning", confirmed_match: "b-critical", reviewed_non_match: "b-good" };
    let k = map[s]; if (!k && s && s.startsWith("closed")) k = "b-neutral"; if (!k && s && (s.includes("error") || s.includes("unavail"))) k = "b-critical";
    return badge((s || DASH).replace(/_/g, " "), k);
  }
  function sourceLine(meta) {
    const parts = [];
    if (meta.source) parts.push(el("span", { text: "Source: " + meta.source }));
    if (meta.as_of) parts.push(el("span", { text: "As of " + fmt.date(meta.as_of) }));
    if (meta.timeliness) parts.push(el("span", { text: String(meta.timeliness).replace(/_/g, "-") }));
    if (meta.data_nature) parts.push(nature(meta.data_nature));
    return el("div", { class: "cardf-f" }, parts);
  }

  // ------------------------------------------------------------------ tables
  function table(node, columns, rows, opts) {
    opts = opts || {};
    if (!rows || !rows.length) return empty(node, opts.empty || "No records.");
    let sortKey = null, dir = 1, data = rows.slice();
    const wrap = el("div", { class: opts.scroll ? "table-wrap table-scroll" : "table-wrap" });
    const tbl = el("table", { class: "table-fine" + (opts.heat ? " heat" : "") });
    const thead = el("thead"), tbody = el("tbody");
    const htr = el("tr");
    columns.forEach((c) => {
      const th = el("th", { class: (c.num ? "num " : "") + (c.sort === false ? "" : "sortable"), text: c.label, scope: "col", title: c.title || null });
      if (c.sort !== false) th.addEventListener("click", () => { dir = sortKey === c.key ? -dir : 1; sortKey = c.key; render(); });
      htr.appendChild(th);
    });
    thead.appendChild(htr); tbl.append(thead, tbody); wrap.appendChild(tbl);
    function render() {
      if (sortKey) data.sort((a, b) => { const x = a[sortKey], y = b[sortKey]; if (x === y) return 0; if (x === null || x === undefined) return 1; if (y === null || y === undefined) return -1; return (x > y ? 1 : -1) * dir; });
      clear(tbody);
      data.forEach((r) => {
        const tr = el("tr", { class: opts.onRow ? "clickable" : "" });
        if (opts.onRow) { tr.tabIndex = 0; tr.addEventListener("click", () => { $$("tr.selected", tbody).forEach((x) => x.classList.remove("selected")); tr.classList.add("selected"); opts.onRow(r); }); tr.addEventListener("keydown", (e) => { if (e.key === "Enter") tr.click(); }); }
        columns.forEach((c) => {
          const td = el("td", { class: c.num ? "num" : "" });
          const v = c.render ? c.render(r) : c.fmt ? c.fmt(r[c.key], r) : fmt.text(r[c.key]);
          if (v instanceof Node) td.appendChild(v); else td.textContent = v;
          if (c.cellStyle) td.setAttribute("style", c.cellStyle(r[c.key], r) || "");
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
    }
    render();
    return mount(node, wrap);
  }
  function pager(node, meta, onPage) {
    if (!meta || !meta.pages || meta.pages <= 1) { if (meta) node.appendChild(el("div", { class: "pager", text: fmt.int(meta.total) + " records" })); return; }
    const prev = el("button", { class: "btn btn-sm btn-outline-secondary", text: "Previous", disabled: meta.page <= 1 });
    const next = el("button", { class: "btn btn-sm btn-outline-secondary", text: "Next", disabled: meta.page >= meta.pages });
    prev.addEventListener("click", () => onPage(meta.page - 1)); next.addEventListener("click", () => onPage(meta.page + 1));
    node.appendChild(el("div", { class: "pager" }, prev, next, el("span", { text: `Page ${meta.page} of ${meta.pages} - ${fmt.int(meta.total)} records` })));
  }
  async function getPage(url) { return api("GET", url, undefined, { raw: true }); }
  function kv(node, pairs) {
    const dl = el("dl", { class: "kv" });
    pairs.forEach(([k, v]) => { dl.appendChild(el("dt", { text: k })); const dd = el("dd"); if (v instanceof Node) dd.appendChild(v); else dd.textContent = v === null || v === undefined || v === "" ? DASH : String(v); dl.appendChild(dd); });
    return mount(node, dl);
  }
  function heatTable(node, labels, matrix) {
    if (!labels || !labels.length || !matrix || !matrix.length) return empty(node, "Not enough data for a correlation matrix.");
    const cols = [{ key: "_row", label: "", sort: false }].concat(labels.map((l, j) => ({
      key: "c" + j, label: l, num: true, sort: false, fmt: (v) => fmt.num(v, 2),
      cellStyle: (v) => { if (!isNum(v)) return ""; const a = Math.min(1, Math.abs(v)); const rgb = v >= 0 ? "35,112,205" : "220,60,61"; return `background: rgba(${rgb},${(a * 0.55).toFixed(2)}); color: ${a > 0.7 ? "#fff" : INK}`; } })));
    const rows = labels.map((l, i) => { const r = { _row: l }; matrix[i].forEach((v, j) => { r["c" + j] = v; }); return r; });
    return table(node, cols, rows);
  }

  // ------------------------------------------------------------------ charts
  const charts = new Map();
  if (window.Chart) {
    Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
    Chart.defaults.font.size = 11;
    Chart.defaults.color = INK2;
    Chart.defaults.borderColor = GRID;
    Chart.defaults.animation = false;
    Chart.defaults.maintainAspectRatio = false;
    Chart.defaults.plugins.legend.labels.boxWidth = 14;
    Chart.defaults.plugins.legend.labels.boxHeight = 2;
    Chart.defaults.plugins.tooltip.backgroundColor = "#1d2733";
    Chart.defaults.plugins.tooltip.titleColor = "#ffffff";
    Chart.defaults.plugins.tooltip.bodyColor = "#e6ebf2";
    Chart.defaults.plugins.tooltip.padding = 8;
    Chart.register({ id: "crosshair", afterDatasetsDraw(chart) {
      const act = chart.tooltip && chart.tooltip.getActiveElements ? chart.tooltip.getActiveElements() : [];
      if (!act.length || chart.config.type !== "line") return;
      const x = act[0].element.x, a = chart.chartArea, c = chart.ctx;
      c.save(); c.strokeStyle = "rgba(25,25,25,.35)"; c.lineWidth = 1; c.beginPath(); c.moveTo(x, a.top); c.lineTo(x, a.bottom); c.stroke(); c.restore();
    } });
  }
  function axisFmt(kind) {
    return kind === "pct" ? (v) => (v * 100).toFixed(0) + "%" : kind === "pct1" ? (v) => (v * 100).toFixed(1) + "%" : kind === "money" ? (v) => fmt.compact(v)
      : kind === "num0" ? (v) => fmt.compact(v) : undefined;
  }
  function makeChart(canvas, config) {
    if (!window.Chart) { canvas.replaceWith(el("div", { class: "state error", text: "Chart library failed to load." })); return null; }
    const prev = charts.get(canvas); if (prev) prev.destroy();
    const ch = new Chart(canvas, config); charts.set(canvas, ch); canvas.setAttribute("role", "img");
    return ch;
  }
  function lineChart(canvas, labels, series, o) {
    o = o || {};
    const datasets = series.map((s, i) => ({ label: s.label, data: s.data, borderColor: s.color || SERIES[i % SERIES.length],
      backgroundColor: s.fill ? (s.fillColor || "rgba(37,125,224,.12)") : (s.color || SERIES[i % SERIES.length]),
      fill: s.fill ? "origin" : false, borderWidth: s.width || 2, pointRadius: 0, pointHoverRadius: 4, tension: 0, spanGaps: true,
      borderDash: s.dash || [], stepped: s.stepped || false }));
    return makeChart(canvas, { type: "line", data: { labels, datasets }, options: {
      interaction: { mode: "index", intersect: false }, scales: {
        x: { grid: { display: false }, border: { color: AXIS }, ticks: { maxTicksLimit: 8, maxRotation: 0, autoSkip: true, callback(v) { const l = this.getLabelForValue(v); return typeof l === "string" ? l.slice(0, 10) : l; } } },
        y: { grid: { color: GRID }, border: { display: false }, ticks: { callback: axisFmt(o.y) }, title: o.yLabel ? { display: true, text: o.yLabel } : undefined,
          suggestedMin: o.yMin, suggestedMax: o.yMax, beginAtZero: !!o.zero } },
      plugins: { legend: { display: series.length > 1, labels: { usePointStyle: true, pointStyle: "line" } },
        tooltip: { callbacks: { label: (c) => " " + (o.tip ? o.tip(c.parsed.y) : fmt.num(c.parsed.y, 2)) + "  " + c.dataset.label } } } } });
  }
  function barChart(canvas, labels, series, o) {
    o = o || {};
    const datasets = series.map((s, i) => ({ label: s.label, data: s.data, backgroundColor: s.colors || s.color || SERIES[i % SERIES.length],
      borderRadius: 4, borderSkipped: "start", borderWidth: 0, maxBarThickness: 34, categoryPercentage: 0.8, barPercentage: 0.9 }));
    const valAxis = { grid: { color: GRID }, border: { display: false }, ticks: { callback: axisFmt(o.y) }, stacked: !!o.stacked, beginAtZero: true,
      title: o.yLabel ? { display: true, text: o.yLabel } : undefined };
    const catAxis = { grid: { display: false }, border: { color: AXIS }, stacked: !!o.stacked, ticks: { autoSkip: !o.horizontal, maxRotation: 0 } };
    return makeChart(canvas, { type: "bar", data: { labels, datasets }, options: {
      indexAxis: o.horizontal ? "y" : "x", interaction: { mode: "nearest", intersect: true },
      scales: o.horizontal ? { x: valAxis, y: catAxis } : { x: catAxis, y: valAxis },
      plugins: { legend: { display: series.length > 1 }, tooltip: { callbacks: { label: (c) => " " + (o.tip ? o.tip(o.horizontal ? c.parsed.x : c.parsed.y) : fmt.num(o.horizontal ? c.parsed.x : c.parsed.y, 2)) + "  " + c.dataset.label } } } } });
  }
  function scatterChart(canvas, datasets, o) {
    o = o || {};
    const ds = datasets.map((d, i) => ({ label: d.label, data: d.data, backgroundColor: d.color || SERIES[i % 3], borderColor: "#ffffff", borderWidth: 2,
      pointRadius: d.radius || 5, pointHoverRadius: (d.radius || 5) + 2, pointHitRadius: 12, showLine: !!d.line, borderDash: d.dash || [],
      ...(d.line ? { borderColor: d.color || SERIES[i % 3], borderWidth: 2, pointRadius: 0 } : {}) }));
    return makeChart(canvas, { type: "scatter", data: { datasets: ds }, options: {
      scales: { x: { grid: { color: GRID }, ticks: { callback: axisFmt(o.x) }, title: { display: !!o.xLabel, text: o.xLabel } },
        y: { grid: { color: GRID }, ticks: { callback: axisFmt(o.y) }, title: { display: !!o.yLabel, text: o.yLabel } } },
      plugins: { legend: { display: ds.length > 1 }, tooltip: { callbacks: { label: (c) => " " + (c.raw.label ? c.raw.label + ": " : "") +
        (o.tipX ? o.tipX(c.parsed.x) : fmt.num(c.parsed.x)) + ", " + (o.tipY ? o.tipY(c.parsed.y) : fmt.num(c.parsed.y)) + "  " + c.dataset.label } } } } });
  }
  function canvas(id, size) {
    let c = $("#" + id + "-canvas");
    if (!c) { c = el("canvas", { id: id + "-canvas" }); mount($("#" + id), el("div", { class: "chart-box " + (size || "") }, c)); }
    return c;
  }
  // "View as table" - every chart's data is reachable without hovering (accessibility)
  function tableToggle(button, canvas, valueFmt) {
    if (!button) return;
    const fresh = button.cloneNode(true); button.replaceWith(fresh); button = fresh;
    button.addEventListener("click", () => {
      const ch = charts.get(canvas); if (!ch) return;
      const host = canvas.closest(".cardf-b") || canvas.parentElement;
      let box = $(".chart-table", host);
      if (box) { box.remove(); button.textContent = "Table"; return; }
      box = el("div", { class: "chart-table table-scroll" }); host.appendChild(box); button.textContent = "Hide table";
      const labels = ch.data.labels && ch.data.labels.length ? ch.data.labels : (ch.data.datasets[0] || { data: [] }).data.map((p, i) => p.label || i + 1);
      const cols = [{ key: "label", label: "Label" }].concat(ch.data.datasets.map((d, j) => ({ key: "d" + j, label: d.label, num: true, fmt: (v) => valueFmt ? valueFmt(v) : fmt.num(v, 4) })));
      const rows = labels.map((l, i) => { const r = { label: l }; ch.data.datasets.forEach((d, j) => { const v = d.data[i]; r["d" + j] = v && typeof v === "object" ? v.y : v; }); return r; });
      table(box, cols, rows.slice(-400));
    });
  }

  // ------------------------------------------------------------------ safe markdown (Copilot answers)
  function escapeHtml(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;"); }
  function inlineMd(s) {
    return s.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, u) => { const url = u.replace(/&amp;/g, "&"); return (/^\/[^/]/.test(url) || /^https:\/\//.test(url)) ? `<a href="${escapeHtml(url)}"${url.startsWith("https") ? ' target="_blank" rel="noopener noreferrer"' : ""}>${t}</a>` : t; })
      .replace(/(^|\s)(\/(?:portfolio|risk|market|backtesting|predictive|fraud|aml|cases|data-sources|copilot|reports|quant|optimization)(?:\?[\w=&%.-]*)?(?:#[\w-]+)?)/g, '$1<a href="$2">$2</a>');
  }
  function markdown(src) {
    const lines = escapeHtml(src || "").split(/\r?\n/);
    let html = "", i = 0;
    while (i < lines.length) {
      const l = lines[i];
      if (/^```/.test(l)) { let code = ""; i++; while (i < lines.length && !/^```/.test(lines[i])) { code += lines[i] + "\n"; i++; } i++; html += `<pre class="mono">${code}</pre>`; continue; }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|[\s:-]+\|/.test(lines[i + 1])) {
        const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inlineMd(c.trim()));
        html += "<table><thead><tr>" + cells(l).map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>"; i += 2;
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { html += "<tr>" + cells(lines[i]).map((c) => `<td>${c}</td>`).join("") + "</tr>"; i++; }
        html += "</tbody></table>"; continue;
      }
      if (/^\s*[-*] /.test(l)) { html += "<ul>"; while (i < lines.length && /^\s*[-*] /.test(lines[i])) { html += "<li>" + inlineMd(lines[i].replace(/^\s*[-*] /, "")) + "</li>"; i++; } html += "</ul>"; continue; }
      if (/^\s*\d+\. /.test(l)) { html += "<ol>"; while (i < lines.length && /^\s*\d+\. /.test(lines[i])) { html += "<li>" + inlineMd(lines[i].replace(/^\s*\d+\. /, "")) + "</li>"; i++; } html += "</ol>"; continue; }
      const h = l.match(/^(#{1,4}) (.*)$/); if (h) { html += `<p><strong>${inlineMd(h[2])}</strong></p>`; i++; continue; }
      if (l.trim() === "") { i++; continue; }
      html += "<p>" + inlineMd(l) + "</p>"; i++;
    }
    return html;
  }

  // ------------------------------------------------------------------ misc
  function qs(name) { return new URLSearchParams(location.search).get(name); }
  function formData(form) { const o = {}; new FormData(form).forEach((v, k) => { o[k] = v; }); return o; }
  function options(select, items, valueKey, labelFn, selected) {
    clear(select);
    items.forEach((it) => { const v = typeof it === "object" ? it[valueKey] : it; const o = el("option", { value: v, text: labelFn ? labelFn(it) : String(v) }); if (String(v) === String(selected)) o.selected = true; select.appendChild(o); });
  }
  function download(url) { const a = el("a", { href: url }); document.body.appendChild(a); a.click(); a.remove(); }
  async function report(type, format, params) {
    const r = await post("/api/v1/reports", { type, format, params });
    toast(`${r.title} (${format.toUpperCase()}) generated`, "ok"); download(r.download_url); return r;
  }
  function exportButtons(type, paramsFn) {
    return el("span", { class: "btn-group btn-group-sm" }, ["pdf", "csv", "json"].map((f) =>
      el("button", { class: "btn btn-outline-secondary", text: f.toUpperCase(), title: "Export " + f.toUpperCase(),
        onclick: (e) => busy(e.currentTarget, () => report(type, f, paramsFn ? paramsFn() : {})) })));
  }
  function ready(fn) { if (document.readyState !== "loading") fn(); else document.addEventListener("DOMContentLoaded", fn); }

  window.FINE = { el, $, $$, clear, mount, fmt, signed, api, get, post, task, toast, loading, empty, fail, guard, busy,
    nature, badge, priority, status, sourceLine, table, pager, getPage, kv, heatTable, lineChart, barChart, scatterChart,
    tableToggle, canvas, markdown, qs, formData, options, download, report, exportButtons, ready, SERIES, STATUS, isNum,
    can: (p) => (document.body.dataset.perms || "").split(" ").includes(p) };
})();
