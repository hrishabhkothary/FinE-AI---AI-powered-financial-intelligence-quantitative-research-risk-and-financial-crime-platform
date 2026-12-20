/* Strategy Backtesting: configure, run, inspect, compare and export event-driven backtests. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let catalog = [], assets = [], selected = new Set();

  function strategy() { return catalog.find((s) => s.key === $("#bt-strategy").value); }

  function renderParams() {
    const s = strategy(); if (!s) return;
    $("#bt-desc").textContent = s.description;
    $("#bt-multi").classList.toggle("hidden", !s.multi_asset);
    $("#bt-single").classList.toggle("hidden", !!s.multi_asset);
    const box = F.clear($("#bt-params"));
    Object.entries(s.params).forEach(([name, spec]) => {
      const id = "p-" + name;
      const input = spec.type === "bool" ? el("select", { id, class: "form-select form-select-sm" }, el("option", { value: "true", text: "yes", selected: spec.default }), el("option", { value: "false", text: "no", selected: !spec.default }))
        : el("input", { id, type: "number", class: "form-control form-control-sm", value: spec.default, min: spec.min, max: spec.max, step: spec.type === "int" ? 1 : "any", title: spec.help });
      box.appendChild(el("div", {}, el("label", { for: id, text: (spec.help || name) }), input));
    });
    if (!Object.keys(s.params).length) box.appendChild(el("div", { class: "small-note", text: "No parameters." }));
  }

  function payload() {
    const s = strategy(), params = {};
    Object.entries(s.params).forEach(([name, spec]) => { const v = $("#p-" + name).value; params[name] = spec.type === "bool" ? v === "true" : Number(v); });
    const pct = (id) => $(id).value === "" ? null : Number($(id).value) / 100;
    return { strategy: s.key, symbols: s.multi_asset ? Array.from(selected) : [$("#bt-symbol").value], parameters: params,
      start_date: $("#bt-start").value || null, end_date: $("#bt-end").value || null, initial_capital: Number($("#bt-capital").value),
      commission_bps: Number($("#bt-comm").value), slippage_bps: Number($("#bt-slip").value), stop_loss_pct: pct("#bt-sl"), take_profit_pct: pct("#bt-tp"),
      benchmark: $("#bt-bench").value };
  }

  function show(r) {
    $("#bt-result").classList.remove("hidden");
    const m = r.metrics, b = r.benchmark_metrics || {}, rel = b.relative || {};
    const t = (label, v, meta) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: label }), el("div", { class: "tile-value" }, v), el("div", { class: "tile-meta", text: meta || "" }));
    F.mount($("#bt-kpis"), [t("Total return", F.signed(m.total_return), "benchmark " + fmt.spct(b.total_return)), t("CAGR", F.signed(m.cagr), "benchmark " + fmt.spct(b.cagr)),
      t("Sharpe ratio", fmt.num(m.sharpe_ratio, 2), "benchmark " + fmt.num(b.sharpe_ratio, 2)), t("Sortino ratio", fmt.num(m.sortino_ratio, 2), ""),
      t("Max drawdown", el("span", { class: "neg", text: fmt.pct(m.max_drawdown) }), "benchmark " + fmt.pct(b.max_drawdown)), t("Calmar ratio", fmt.num(m.calmar_ratio, 2), ""),
      t("Win rate", fmt.pct(m.win_rate, 1), fmt.int(m.number_of_trades) + " closed trades"), t("Profit factor", fmt.num(m.profit_factor, 2), ""),
      t("Exposure", fmt.pct(m.exposure, 0), "time in market " + fmt.pct(m.time_in_market, 0)), t("Turnover (ann.)", fmt.num(m.turnover_annualized, 2) + "x", "")]);
    const c = r.equity_curve, L = c.map((p) => p[0]);
    F.lineChart(F.canvas("eq", "lg"), L, [{ label: r.name, data: c.map((p) => p[1]) }, { label: r.benchmark || "Benchmark", data: c.map((p) => p[2]) }], { y: "money", tip: (v) => fmt.money(v) });
    F.tableToggle($("#eq-tbl"), F.canvas("eq", "lg"), (v) => fmt.money(v));
    F.lineChart(F.canvas("btdd", "sm"), L, [{ label: "Drawdown", data: c.map((p) => p[3]), fill: true, color: F.STATUS.critical, fillColor: "rgba(220,60,61,.12)" }], { y: "pct", tip: (v) => fmt.pct(v) });
    F.tableToggle($("#btdd-tbl"), F.canvas("btdd", "sm"), (v) => fmt.pct(v));
    const keys = [["total_return", "Total return", fmt.pct], ["cagr", "CAGR", fmt.pct], ["annualized_return", "Annualised return (arith.)", fmt.pct], ["annualized_volatility", "Annualised volatility", fmt.pct],
      ["sharpe_ratio", "Sharpe ratio", (v) => fmt.num(v, 3)], ["sortino_ratio", "Sortino ratio", (v) => fmt.num(v, 3)], ["calmar_ratio", "Calmar ratio", (v) => fmt.num(v, 3)],
      ["max_drawdown", "Max drawdown", fmt.pct], ["max_drawdown_duration_bars", "Max DD duration (bars)", fmt.int], ["downside_deviation_annualized", "Downside deviation", fmt.pct],
      ["win_rate", "Win rate", fmt.pct], ["profit_factor", "Profit factor", (v) => fmt.num(v, 2)], ["average_win", "Average win", (v) => fmt.money(v)], ["average_loss", "Average loss", (v) => fmt.money(v)],
      ["number_of_trades", "Number of trades", fmt.int], ["exposure", "Exposure", fmt.pct], ["turnover_annualized", "Turnover (ann.)", (v) => fmt.num(v, 2)], ["final_equity", "Final equity", (v) => fmt.money(v)]];
    F.table($("#btm"), [{ key: "k", label: "Metric", sort: false }, { key: "s", label: "Strategy", num: true, sort: false }, { key: "b", label: "Benchmark", num: true, sort: false }],
      keys.map(([k, label, f]) => ({ k: label, s: f(m[k]), b: f(b[k]) })).concat([{ k: "Beta vs benchmark", s: fmt.num(rel.beta, 3), b: "" }, { k: "Alpha (ann., Jensen)", s: fmt.pct(rel.alpha_annualized), b: "" },
        { k: "Information ratio", s: fmt.num(rel.information_ratio, 3), b: "" }, { k: "Tracking error", s: fmt.pct(rel.tracking_error), b: "" }]), { scroll: true });
    const prov = r.data_provenance || {}, inst = prov.instruments || {};
    F.mount($("#btnotes"), el("div", {}, (r.warnings || []).map((w) => el("div", { class: "notice warn", text: w })),
      el("div", { class: "small-note mb-1", text: "Assumptions" }), el("ul", {}, (r.assumptions || []).map((a) => el("li", { text: a }))),
      el("div", { class: "small-note mb-1", text: "Data provenance" }), el("ul", {}, Object.entries(inst).map(([s, p]) => el("li", {}, `${s}: ${p.source} - ${p.observations} obs. - as of ${fmt.date(p.as_of)} `, F.nature(p.data_nature)))),
      prov.risk_free ? el("div", { class: "small-note", text: `Risk-free rate used: ${fmt.pct(prov.risk_free.used)} (${prov.risk_free.source})` }) : null));
    F.table($("#trades"), [{ key: "symbol", label: "Instrument" }, { key: "entry_date", label: "Entry", fmt: fmt.date }, { key: "entry_price", label: "Entry price", num: true, fmt: fmt.price },
      { key: "exit_date", label: "Exit", fmt: fmt.date }, { key: "exit_price", label: "Exit price", num: true, fmt: fmt.price }, { key: "quantity", label: "Qty", num: true, fmt: (v) => fmt.num(v, 4) },
      { key: "pnl", label: "P&L", num: true, render: (t) => F.signed(t.pnl, (v) => fmt.money(v, 2)) }, { key: "return_pct", label: "Return", num: true, render: (t) => F.signed(t.return_pct) },
      { key: "fees", label: "Fees", num: true, fmt: (v) => fmt.money(v, 2) }, { key: "bars_held", label: "Bars", num: true, fmt: fmt.int }, { key: "exit_reason", label: "Exit reason" }],
    r.trades, { scroll: true, empty: "No trades were generated." });
    const act = $("#eq-actions"); const old = $(".btn-group", act); if (old) old.remove();
    act.prepend(F.exportButtons("backtest", () => ({ run_id: r.id })));
    $("#bt-result").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function runs() {
    const res = await F.guard($("#runs"), () => F.getPage("/api/v1/backtests?per_page=50"));
    if (!res) return;
    selected.clear();
    const chosen = new Set();
    F.table($("#runs"), [{ key: "_c", label: "", sort: false, render: (r) => { const c = el("input", { type: "checkbox", "aria-label": "Select run " + r.id }); c.addEventListener("click", (e) => { e.stopPropagation(); if (c.checked) chosen.add(r.id); else chosen.delete(r.id); }); return c; } },
      { key: "id", label: "#", num: true }, { key: "name", label: "Run" }, { key: "start_date", label: "From", fmt: fmt.date }, { key: "end_date", label: "To", fmt: fmt.date },
      { key: "metrics", label: "Total return", num: true, sort: false, render: (r) => F.signed(r.metrics.total_return) }, { key: "_s", label: "Sharpe", num: true, sort: false, render: (r) => fmt.num(r.metrics.sharpe_ratio, 2) },
      { key: "_d", label: "Max DD", num: true, sort: false, render: (r) => fmt.pct(r.metrics.max_drawdown) }, { key: "created_at", label: "Created", fmt: fmt.dt }],
    res.data, { onRow: async (r) => show(await F.get("/api/v1/backtests/" + r.id)), empty: "No backtests yet." });
    const bar = el("div", { class: "pager" }, el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: "Compare selected", onclick: () => compare(Array.from(chosen)) }),
      F.can("research:run") ? el("button", { class: "btn btn-sm btn-outline-danger", type: "button", text: "Delete selected", onclick: async () => {
        if (!chosen.size || !confirm(`Delete ${chosen.size} backtest run(s)?`)) return;
        for (const id of chosen) await F.api("DELETE", "/api/v1/backtests/" + id);
        F.toast("Deleted", "ok"); runs(); } }) : null);
    $("#runs").appendChild(bar);
  }

  async function compare(ids) {
    if (ids.length < 2 || ids.length > 6) return F.toast("Tick between 2 and 6 runs.", "err");
    const c = await F.post("/api/v1/backtests/compare", { ids });
    $("#cmp-wrap").classList.remove("hidden");
    F.lineChart(F.canvas("cmp", "lg"), c.labels, c.series.map((s) => ({ label: `#${s.id} ${s.name}`, data: s.values })), { tip: (v) => fmt.num(v, 1) });
    F.tableToggle($("#cmp-tbl"), F.canvas("cmp", "lg"), (v) => fmt.num(v, 2));
    F.table($("#cmptbl"), [{ key: "id", label: "#", num: true }, { key: "name", label: "Run" }, { key: "period", label: "Period" },
      { key: "total_return", label: "Total return", num: true, fmt: fmt.pct }, { key: "cagr", label: "CAGR", num: true, fmt: fmt.pct }, { key: "annualized_volatility", label: "Vol", num: true, fmt: fmt.pct },
      { key: "sharpe_ratio", label: "Sharpe", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "sortino_ratio", label: "Sortino", num: true, fmt: (v) => fmt.num(v, 2) },
      { key: "max_drawdown", label: "Max DD", num: true, fmt: fmt.pct }, { key: "win_rate", label: "Win rate", num: true, fmt: fmt.pct }, { key: "number_of_trades", label: "Trades", num: true, fmt: fmt.int }], c.table);
    $("#cmptbl").appendChild(el("div", { class: "small-note mt-2", text: c.note }));
    $("#cmp-wrap").scrollIntoView({ behavior: "smooth" });
  }

  async function init() {
    [catalog, assets] = await Promise.all([F.get("/api/v1/strategies"), F.get("/api/v1/market/assets")]);
    const tradable = assets.filter((a) => a.as_of);
    F.options($("#bt-strategy"), catalog.filter((s) => s.key !== "buy_and_hold").concat(catalog.filter((s) => s.key === "buy_and_hold")), "key", (s) => s.label);
    F.options($("#bt-symbol"), tradable, "symbol", (a) => `${a.symbol} - ${a.name}`, "VTI");
    F.options($("#bt-bench"), tradable, "symbol", (a) => a.symbol, "VTI");
    const uni = $("#bt-universe");
    tradable.filter((a) => a.investable).forEach((a) => { selected.add(a.symbol); const cb = el("input", { type: "checkbox", checked: true, value: a.symbol }); cb.addEventListener("change", () => cb.checked ? selected.add(a.symbol) : selected.delete(a.symbol)); uni.appendChild(el("label", {}, cb, a.symbol)); });
    $("#bt-strategy").addEventListener("change", renderParams); renderParams();
    if (!F.can("research:run")) { $("#bt-run").disabled = true; $("#bt-run").title = "Requires the research:run permission"; }
    $("#bt-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#bt-run"), async () => { const r = await F.post("/api/v1/backtests", payload()); F.toast("Backtest completed in " + r.runtime_ms + " ms", "ok"); show(r); runs(); }); });
    runs();
    const runId = F.qs("run"); if (runId) show(await F.get("/api/v1/backtests/" + runId));
  }
  F.ready(init);
})();
