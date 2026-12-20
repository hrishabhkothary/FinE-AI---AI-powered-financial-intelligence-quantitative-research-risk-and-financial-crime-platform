/* Executive Overview - every figure comes from /api/v1/dashboard (live services, no hard-coded numbers). */
(function () {
  const F = FINE, { el, $, fmt } = F;
  const PRIO_COLOR = { critical: F.STATUS.critical, high: F.STATUS.serious, medium: F.STATUS.warning, low: "#9aa4b2" };

  function tile(label, value, meta, href) {
    const t = el("div", { class: "tile" + (href ? " clickable" : "") }, el("div", { class: "tile-label", text: label }),
      value instanceof Node ? el("div", { class: "tile-value" }, value) : el("div", { class: "tile-value", text: value }),
      meta ? (meta instanceof Node ? el("div", { class: "tile-meta" }, meta) : el("div", { class: "tile-meta", text: meta })) : null);
    if (href) t.addEventListener("click", () => { location.href = href; });
    return t;
  }

  function kpis(d) {
    const p = d.portfolio && !d.portfolio.error ? d.portfolio : null, pr = (p && p.period_returns) || {};
    const tiles = [];
    if (p) {
      tiles.push(tile("Portfolio value", fmt.money(p.total_value), el("span", {}, "Day P&L est. ", F.signed(p.day_pnl_estimate, (v) => fmt.money(v))), "/portfolio?id=" + p.id));
      tiles.push(tile("Unrealised P&L", F.signed(p.unrealized_pnl, (v) => fmt.money(v)), "realised " + fmt.money(p.realized_pnl), "/portfolio?id=" + p.id));
      tiles.push(tile("Return (1 month)", F.signed(pr["1M"]), "YTD " + fmt.spct(pr.YTD) + " - benchmark YTD " + fmt.spct((p.benchmark_returns || {}).YTD)));
    } else tiles.push(tile("Portfolio", "None yet", "Create one in Portfolio Management", "/portfolio"));
    if (d.risk) tiles.push(tile(`VaR ${fmt.pct(d.risk.confidence, 0)} (1-day, hist.)`, fmt.money(d.risk.historical_var_amount), "ES " + fmt.money(d.risk.historical_es_amount) + " - " + fmt.date(d.risk.as_of), "/risk"));
    else if (p) tiles.push(tile("Value at Risk", "Not computed", "Generate a risk report", "/risk"));
    if (!d.fraud.restricted) tiles.push(tile("Open fraud alerts", fmt.int(d.fraud.open), "critical " + fmt.int((d.fraud.open_by_priority || {}).critical || 0), "/fraud"));
    if (!d.aml.restricted) tiles.push(tile("Open AML alerts", fmt.int(d.aml.open), "high-risk customers " + fmt.int(((d.aml.customers_by_risk || {}).high || 0) + ((d.aml.customers_by_risk || {}).very_high || 0)), "/aml"));
    if (!d.cases.restricted) tiles.push(tile("Open investigations", fmt.int(d.cases.open), fmt.int(d.cases.total) + " cases in total", "/cases"));
    F.mount($("#kpis"), tiles);
  }

  function market(d) {
    if (!d.market.length) return F.empty($("#market"), "No market data loaded yet. An administrator can load it from Data Sources.");
    F.mount($("#market"), el("div", { class: "mkt-grid" }, d.market.map((m) => el("a", { class: "mkt", href: "/market?symbol=" + encodeURIComponent(m.symbol), style: "color:inherit;text-decoration:none" },
      el("div", { class: "d-flex justify-content-between" }, el("span", { class: "sym", text: m.symbol }), F.signed(m.change_1d)),
      el("div", { class: "nm", text: m.name }), el("div", { class: "px", text: fmt.price(m.last) }),
      el("div", { class: "meta", text: "YTD " + fmt.spct(m.change_ytd) + " - as of " + fmt.date(m.as_of) }),
      el("div", { class: "meta" }, (m.source || "") + " ", m.stale ? F.badge("stale", "b-warning") : null)))));
  }

  function portfolio(d) {
    const p = d.portfolio;
    if (!p || p.error || !p.chart || !p.chart.dates.length) {
      ["#perf", "#alloc", "#dd"].forEach((s) => F.empty($(s), p && p.error ? p.error : "No portfolio history yet."));
      return;
    }
    const series = [{ label: p.name, data: p.chart.index }];
    if (p.chart.benchmark.length) series.push({ label: "Benchmark " + (p.benchmark || ""), data: p.chart.benchmark });
    F.lineChart(F.canvas("perf", ""), p.chart.dates, series, { tip: (v) => fmt.num(v, 2) });
    F.tableToggle($("#perf-tbl"), F.canvas("perf", ""), (v) => fmt.num(v, 2));
    F.barChart(F.canvas("alloc", ""), p.allocation.map((a) => a.name), [{ label: "Weight", data: p.allocation.map((a) => a.weight) }], { horizontal: true, y: "pct", tip: (v) => fmt.pct(v) });
    F.tableToggle($("#alloc-tbl"), F.canvas("alloc", ""), (v) => fmt.pct(v));
    F.lineChart(F.canvas("dd", "sm"), p.chart.dates, [{ label: "Drawdown", data: p.chart.drawdown, fill: true, color: F.STATUS.critical, fillColor: "rgba(220,60,61,.12)" }], { y: "pct", tip: (v) => fmt.pct(v) });
    F.tableToggle($("#dd-tbl"), F.canvas("dd", "sm"), (v) => fmt.pct(v));
    F.mount($("#perf-foot"), F.sourceLine({ source: "FinE AI portfolio engine on stored end-of-day prices", as_of: p.as_of }));
    $("#asof").textContent = "Valuation as of " + fmt.date(p.as_of) + (p.warnings.length ? " - " + p.warnings.join("; ") : "");
  }

  function macro(d) {
    const m = d.macro || {};
    const rows = [["10-year Treasury yield", m.UST_10Y, (v) => fmt.num(v, 2) + "%"], ["2-year Treasury yield", m.UST_2Y, (v) => fmt.num(v, 2) + "%"],
      ["3-month Treasury yield", m.UST_3M, (v) => fmt.num(v, 2) + "%"], ["2s10s curve spread", m.SPREAD_2S10S, (v) => fmt.num(v, 2) + " pp"],
      ["CPI inflation (YoY)", m.CPI_YOY, (v) => fmt.num(v, 2) + "%"], ["Unemployment rate", m.US_UNEMPLOYMENT, (v) => fmt.num(v, 1) + "%"],
      ["EUR/USD (H.10)", m.FX_EURUSD, (v) => fmt.num(v, 4)], ["U.S. real GDP growth", m.US_GDP_GROWTH, (v) => fmt.num(v, 2) + "%"]];
    F.mount($("#macro"), el("ul", { class: "list-plain" }, rows.map(([label, o, f]) => el("li", { class: "d-flex justify-content-between gap-2" },
      el("span", {}, label, el("div", { class: "small-note", text: o ? (o.source || "") + " - " + fmt.date(o.as_of) : "not loaded" })),
      el("strong", { class: "num", text: o ? f(o.value) : "\u2014" })))));
  }

  function signals(d) {
    F.table($("#signals"), [{ key: "symbol", label: "Instrument" },
      { key: "sma_crossover", label: "MA 50/200", render: (r) => F.badge(r.sma_crossover, r.sma_crossover === "LONG" ? "b-good" : "b-neutral") },
      { key: "momentum", label: "Momentum 126d", render: (r) => F.badge(r.momentum, r.momentum === "LONG" ? "b-good" : "b-neutral") },
      { key: "rsi", label: "RSI 30/70", render: (r) => F.badge(r.rsi, r.rsi === "LONG" ? "b-good" : "b-neutral") },
      { key: "as_of", label: "As of", fmt: fmt.date }], d.signals, { empty: "Signals appear once price history is loaded." });
    if (d.unusual_volatility.length) $("#signals").appendChild(el("div", { class: "notice warn mt-2" }, "Unusual volatility: ",
      d.unusual_volatility.map((u) => `${u.symbol} (20d vol ${fmt.pct(u.vol_20d, 1)}, z=${fmt.num(u.vol_zscore, 1)})`).join(", ")));
  }

  function preds(d) {
    F.table($("#preds"), [{ key: "model", label: "Model" }, { key: "subject", label: "Subject" }, { key: "as_of", label: "Data as of", fmt: fmt.date },
      { key: "target_date", label: "Target date", fmt: fmt.date },
      { key: "predicted_value", label: "Prediction", num: true, render: (r) => r.predicted_label ? `${r.predicted_label}${r.probability != null ? " (p=" + fmt.num(r.probability, 2) + ")" : ""}` : fmt.pct(r.predicted_value, 2) },
      { key: "lower", label: "80% interval", num: true, render: (r) => r.lower != null ? `${fmt.pct(r.lower, 1)} to ${fmt.pct(r.upper, 1)}` : "\u2014" }],
    d.predictions, { empty: "No predictions stored yet (Predictive Intelligence)." });
  }

  function crime(d) {
    if (d.fraud.restricted) F.empty($("#fraud"), "Requires the fraud:read permission.");
    else {
      const order = ["critical", "high", "medium", "low"], ob = d.fraud.open_by_priority || {};
      F.barChart(F.canvas("fraud", "sm"), order, [{ label: "Open alerts", data: order.map((k) => ob[k] || 0), colors: order.map((k) => PRIO_COLOR[k]) }], { tip: (v) => fmt.int(v) });
      F.tableToggle($("#fraud-tbl"), F.canvas("fraud", "sm"), fmt.int);
    }
    if (d.aml.restricted) F.empty($("#aml"), "Requires the aml:read permission.");
    else {
      const br = d.aml.by_rule || {}, keys = Object.keys(br).sort();
      if (!keys.length) F.empty($("#aml"), "No AML alerts yet.");
      else { F.barChart(F.canvas("aml", "sm"), keys, [{ label: "Alerts", data: keys.map((k) => br[k]) }], { tip: (v) => fmt.int(v) }); F.tableToggle($("#aml-tbl"), F.canvas("aml", "sm"), fmt.int); }
    }
    if (d.cases.restricted) F.empty($("#cases"), "Requires the cases:read permission.");
    else {
      const bs = d.cases.by_status || {};
      F.mount($("#cases"), el("ul", { class: "list-plain" }, (d.cases.statuses || Object.keys(bs)).map((s) => el("li", { class: "d-flex justify-content-between" }, F.status(s), el("strong", { class: "num", text: fmt.int(bs[s] || 0) })))),
        el("div", { class: "small-note mt-2", text: "Open by type: " + (Object.entries(d.cases.open_by_type || {}).map(([k, v]) => k + " " + v).join(", ") || "none") }));
    }
  }

  function models(d) {
    F.table($("#models"), [{ key: "name", label: "Model", render: (r) => el("a", { href: "/predictive?model=" + r.id, text: r.task_label + " - " + r.subject }) },
      { key: "algorithm", label: "Algorithm" }, { key: "backend", label: "Backend" },
      { key: "headline_metrics", label: "Held-out metrics", sort: false, render: (r) => Object.entries(r.headline_metrics).slice(0, 3).map(([k, v]) => `${k} ${fmt.num(v, 3)}`).join(" | ") || "\u2014" }],
    d.models, { empty: "No models trained yet." });
  }

  function fresh(d) {
    F.table($("#fresh"), [{ key: "name", label: "Source" }, { key: "data_nature", label: "Nature", render: (r) => F.nature(r.data_nature) },
      { key: "last_success_at", label: "Last success", fmt: fmt.dt }, { key: "last_status", label: "Status", render: (r) => F.status(r.last_status) },
      { key: "record_count", label: "Records", num: true, fmt: fmt.int }], d.data_freshness, { empty: "No data loaded yet." });
  }

  async function load(pid) {
    const d = await F.guard($("#market"), () => F.get("/api/v1/dashboard" + (pid ? "?portfolio_id=" + pid : "")), "Loading overview...");
    if (!d) return;
    const sel = $("#pf");
    if (d.portfolios.length) F.options(sel, d.portfolios, "id", (p) => `${p.name} (${p.type})`, d.portfolio && d.portfolio.id);
    else { F.mount(sel, el("option", { text: "No portfolios yet" })); sel.disabled = true; }
    kpis(d); market(d); portfolio(d); macro(d); signals(d); preds(d); crime(d); models(d); fresh(d);
  }

  F.ready(() => { $("#pf").addEventListener("change", (e) => load(e.target.value)); load(); });
})();
