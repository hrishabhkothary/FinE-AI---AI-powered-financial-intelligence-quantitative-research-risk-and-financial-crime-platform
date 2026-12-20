/* Risk Analytics: VaR / ES suite, contributions, stress testing, credit risk and stored reports. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  const custom = [];

  async function compute(e) {
    if (e) e.preventDefault();
    const pid = $("#pf").value; if (!pid) return;
    await F.busy($("#r-run"), async () => {
      const r = await F.post(`/api/v1/risk/${pid}/compute`, { confidence: Number($("#r-conf").value), horizon: Number($("#r-h").value), lookback: Number($("#r-lb").value), simulations: Number($("#r-sims").value) });
      const s = r.summary, c = r.confidence, mc = r.monte_carlo;
      const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value", text: v }), el("div", { class: "tile-meta", text: m || "" }));
      F.mount($("#kpis"), [t("Portfolio value", fmt.money(r.portfolio_value), `${r.observations} obs. ${fmt.date(r.period[0])} to ${fmt.date(r.period[1])}`),
        t(`Historical VaR ${fmt.pct(c, 1)}, ${r.horizon_days}d`, fmt.money(s.historical_var_amount), fmt.pct(s.historical_var) + " of value"),
        t(`Expected Shortfall ${fmt.pct(c, 1)}`, fmt.money(s.historical_es_amount), fmt.pct(s.historical_es) + " of value"),
        t("Volatility (ann.)", fmt.pct(s.annualized_volatility), "downside dev. " + fmt.pct(s.downside_deviation_annualized)),
        t("Beta", fmt.num(r.portfolio_beta, 2), "vs " + (r.benchmark || "benchmark")), t("Max drawdown", fmt.pct(s.max_drawdown), "over the lookback window"),
        t("Cash weight", fmt.pct(r.cash_weight, 1), "treated as riskless")]);
      F.table($("#var"), [{ key: "m", label: "Method", sort: false }, { key: "v", label: "VaR %", num: true, sort: false }, { key: "va", label: "VaR amount", num: true, sort: false },
        { key: "e", label: "ES %", num: true, sort: false }, { key: "ea", label: "ES amount", num: true, sort: false }],
      [{ m: "Historical simulation", v: fmt.pct(s.historical_var), va: fmt.money(s.historical_var_amount), e: fmt.pct(s.historical_es), ea: fmt.money(s.historical_es_amount) },
        { m: "Parametric (normal)", v: fmt.pct(s.parametric_var), va: fmt.money(s.parametric_var_amount), e: fmt.pct(s.parametric_es), ea: fmt.money(s.parametric_es_amount) },
        { m: "Historical bootstrap", v: fmt.pct(s.bootstrap_var), va: fmt.money(s.bootstrap_var_amount), e: fmt.pct(s.bootstrap_es), ea: fmt.money(s.bootstrap_es_amount) },
        { m: `Monte Carlo (${fmt.int(mc.simulations)} sims)`, v: fmt.pct(mc.var), va: fmt.money(mc.var_amount), e: fmt.pct(mc.es), ea: fmt.money(mc.es_amount) }]);
      $("#var").appendChild(el("div", { class: "small-note mt-2", text: `Worst day ${fmt.pct(s.worst_day)}, best day ${fmt.pct(s.best_day)}. VaR is an estimate under stated assumptions, not a maximum loss.` }));
      const bt = r.var_backtest || {};
      if (bt.available) F.kv($("#vbt"), [["Window", bt.window + " days"], ["Tests", fmt.int(bt.tests)], ["Exceptions", fmt.int(bt.exceptions)], ["Expected", fmt.num(bt.expected, 1)],
        ["Exception rate", fmt.pct(bt.exception_rate, 2)], ["Reading", bt.exceptions > 1.5 * bt.expected ? F.badge("more exceptions than expected", "b-serious") : F.badge("consistent with the confidence level", "b-good")]]);
      else F.empty($("#vbt"), "Not available: " + (bt.reason || "insufficient history"));
      const h = mc.histogram, mids = h.counts.map((_, i) => (h.edges[i] + h.edges[i + 1]) / 2);
      F.barChart(F.canvas("mc", ""), mids.map((m) => fmt.pct(m, 1)), [{ label: "Simulations", data: h.counts, colors: mids.map((m) => m <= -mc.var ? F.STATUS.critical : F.SERIES[0]) }], { tip: fmt.int });
      F.tableToggle($("#mc-tbl"), F.canvas("mc", ""), fmt.int);
      const ct = r.contributions;
      F.barChart(F.canvas("rc", ""), ct.map((x) => x.symbol), [{ label: "Share of volatility", data: ct.map((x) => x.pct_of_risk) }, { label: "Weight", data: ct.map((x) => x.weight) }], { y: "pct", tip: (v) => fmt.pct(v, 1) });
      F.tableToggle($("#rc-tbl"), F.canvas("rc", ""), (v) => fmt.pct(v, 1));
      F.table($("#rctbl"), [{ key: "symbol", label: "Asset" }, { key: "weight", label: "Weight", num: true, fmt: (v) => fmt.pct(v, 1) },
        { key: "marginal_contribution", label: "Marginal (daily)", num: true, fmt: (v) => fmt.num(v, 4) }, { key: "pct_of_risk", label: "% of risk", num: true, fmt: (v) => fmt.pct(v, 1) },
        { key: "component_var", label: `Component VaR ${fmt.pct(c, 0)}`, num: true, fmt: (v) => fmt.money(v) }, { key: "_b", label: "Beta", num: true, sort: false, render: (x) => fmt.num(r.betas[x.symbol], 2) }], ct);
      F.heatTable($("#corr"), r.correlation.labels, r.correlation.matrix);
      F.mount($("#assume"), el("ul", {}, r.assumptions.map((a) => el("li", { text: a }))),
        el("div", { class: "small-note mb-1", text: "Data freshness" }), el("ul", {}, r.data_freshness.map((f) => el("li", {}, `${f.symbol}: as of ${fmt.date(f.as_of)} - ${f.source} `, F.nature(f.data_nature)))));
    });
  }

  async function stress() {
    const pid = $("#pf").value; if (!pid) return;
    const keys = F.$$("#sc-list input:checked").map((c) => c.value);
    await F.busy($("#sc-run"), async () => {
      const r = await F.post(`/api/v1/risk/${pid}/stress`, { scenarios: keys, custom: custom.length ? [{ type: "custom", label: "Custom shocks", shocks: Object.fromEntries(custom) }] : [] });
      const rows = r.results;
      F.table($("#sres"), [{ key: "scenario", label: "Scenario" }, { key: "pnl", label: "P&L", num: true, render: (x) => x.error ? F.badge("not computed", "b-warning") : F.signed(x.pnl, (v) => fmt.money(v)) },
        { key: "pnl_pct", label: "P&L %", num: true, render: (x) => F.signed(x.pnl_pct) }, { key: "value_after", label: "Value after", num: true, fmt: (v) => fmt.money(v) },
        { key: "note", label: "Note", render: (x) => x.error || x.note || (x.window ? `${x.window.start} to ${x.window.end}` : "") }], rows, { onRow: detail });
      const ok = rows.filter((x) => !x.error);
      const box = $("#sres"), cv = el("div", { class: "chart-box mt-3" }), c = el("canvas", { id: "sres-canvas" }); cv.appendChild(c); box.appendChild(cv);
      F.barChart(c, ok.map((x) => x.scenario), [{ label: "P&L", data: ok.map((x) => x.pnl), colors: ok.map((x) => x.pnl < 0 ? F.STATUS.critical : F.SERIES[0]) }], { horizontal: true, y: "money", tip: (v) => fmt.money(v) });
      F.tableToggle($("#sres-tbl"), c, (v) => fmt.money(v));
      F.mount($("#sassume"), el("ul", {}, r.assumptions.map((a) => el("li", { text: a }))), el("div", { class: "small-note", text: "Rate sensitivity: " + r.rate_sensitivity_source }));
      if (ok.length) detail(ok[0]);
    });
  }
  function detail(x) {
    if (!x.positions) return F.empty($("#sdetail"), x.error || "No position detail.");
    $("#sdetail-title").textContent = "Position-level impact - " + x.scenario;
    F.table($("#sdetail"), [{ key: "symbol", label: "Asset" }, { key: "value_before", label: "Value before", num: true, fmt: (v) => fmt.money(v) },
      { key: "shock_pct", label: "Shock", num: true, render: (p) => F.signed(p.shock_pct) }, { key: "pnl", label: "P&L", num: true, render: (p) => F.signed(p.pnl, (v) => fmt.money(v)) },
      { key: "value_after", label: "Value after", num: true, fmt: (v) => fmt.money(v) }, { key: "note", label: "Basis" }], x.positions);
  }

  async function credit() {
    const d = await F.guard($("#cmodel"), () => F.get("/api/v1/credit/summary"));
    if (!d) return;
    if (!d.loaded) { F.empty($("#cmodel"), d.message); return; }
    const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value", text: v }), el("div", { class: "tile-meta", text: m || "" }));
    const s = d.summary || {};
    F.mount($("#ckpis"), [t("Exposures", fmt.int(d.exposures), d.scored + " scored"), t("Total EAD", fmt.compact(s.total_ead) + " DEM", "exposure at default"),
      t("Expected credit loss", fmt.compact(s.total_ecl) + " DEM", "ECL rate " + fmt.pct(s.ecl_rate)), t("Observed default rate", fmt.pct(d.observed_default_rate, 1), "label in the dataset")]);
    if (!d.model) { F.empty($("#cmodel"), "No PD model trained yet - use the form below."); return; }
    const m = d.model.metrics || {};
    F.kv($("#cmodel"), [["Model", `${d.model.name} v${d.model.version}`], ["Algorithm", d.model.algorithm], ["ROC-AUC (test)", fmt.num(m.roc_auc, 3)], ["Gini", fmt.num(m.gini, 3)],
      ["KS statistic", fmt.num(m.ks, 3)], ["Brier score", fmt.num(m.brier, 4)], ["LGD / CCF", `${fmt.pct(d.model.lgd, 0)} / ${fmt.pct(d.model.ccf, 0)}`],
      ["Cost-optimal threshold", m.cost_optimal_threshold ? fmt.num(m.cost_optimal_threshold.threshold, 2) + " (" + m.cost_optimal_threshold.cost_matrix + ")" : "\u2014"], ["Trained", fmt.dt(d.model.created_at)]]);
    $("#cmodel").appendChild(el("div", { class: "notice warn mt-2", text: d.disclaimer }));
    const g = s.by_grade || [];
    F.barChart(F.canvas("cgrade", ""), g.map((x) => x.grade), [{ label: "Expected credit loss (DEM)", data: g.map((x) => x.ecl) }], { y: "money", tip: (v) => fmt.num(v, 0) + " DEM" });
    F.tableToggle($("#cgrade-tbl"), F.canvas("cgrade", ""), (v) => fmt.num(v, 0));
    F.table($("#cgtbl"), [{ key: "grade", label: "Grade" }, { key: "count", label: "Loans", num: true, fmt: fmt.int }, { key: "avg_pd", label: "Avg predicted PD", num: true, fmt: (v) => fmt.pct(v, 1) },
      { key: "observed_default_rate", label: "Observed default rate", num: true, fmt: (v) => fmt.pct(v, 1) }, { key: "ead", label: "EAD (DEM)", num: true, fmt: fmt.compact }, { key: "ecl_rate", label: "ECL / EAD", num: true, fmt: (v) => fmt.pct(v, 1) }], g);
    F.table($("#ctop"), [{ key: "external_id", label: "Loan" }, { key: "purpose", label: "Purpose" }, { key: "duration_months", label: "Months", num: true },
      { key: "ead", label: "EAD", num: true, fmt: (v) => fmt.num(v, 0) }, { key: "pd", label: "PD", num: true, fmt: (v) => fmt.pct(v, 1) }, { key: "grade", label: "Grade" },
      { key: "ecl", label: "ECL", num: true, fmt: (v) => fmt.num(v, 0) }, { key: "observed_default", label: "Observed bad", fmt: fmt.bool }], d.top_ecl);
  }

  async function reports() {
    const rows = await F.guard($("#reports"), () => F.get("/api/v1/risk/reports"));
    if (!rows) return;
    F.table($("#reports"), [{ key: "id", label: "#", num: true }, { key: "portfolio_name", label: "Portfolio" }, { key: "as_of_date", label: "As of", fmt: fmt.date },
      { key: "confidence", label: "Confidence", num: true, fmt: (v) => fmt.pct(v, 1) }, { key: "portfolio_value", label: "Value", num: true, fmt: (v) => fmt.money(v) }, { key: "created_at", label: "Created", fmt: fmt.dt }],
    rows, { empty: "No stored reports yet.", onRow: async (r) => {
      const d = await F.get("/api/v1/risk/reports/" + r.id);
      F.mount($("#rep-detail"), el("section", { class: "cardf detail-panel" }, el("div", { class: "cardf-h" }, el("h2", { text: `Risk report #${d.id} - ${d.portfolio_name}` }), el("div", { class: "actions" }, F.exportButtons("risk", () => ({ report_id: d.id })))),
        el("div", { class: "cardf-b" }, el("div", { class: "small-note mb-1", text: "Recommended areas for further investigation" }), el("ul", {}, d.recommendations.map((x) => el("li", { text: x }))),
          el("div", { class: "small-note", text: `Historical VaR ${fmt.pct(d.metrics.summary.historical_var)} (${fmt.money(d.metrics.summary.historical_var_amount)}), ES ${fmt.money(d.metrics.summary.historical_es_amount)}, volatility ${fmt.pct(d.metrics.summary.annualized_volatility)}.` }))));
    } });
  }

  async function init() {
    const [pfs, scen, assets] = await Promise.all([F.get("/api/v1/portfolios"), F.get("/api/v1/risk/scenarios"), F.get("/api/v1/market/assets?investable=1")]);
    if (!pfs.length) { F.mount($("#pf"), el("option", { text: "No portfolios" })); F.empty($("#var"), "Create a portfolio first (Portfolio Management)."); }
    else F.options($("#pf"), pfs, "id", (p) => p.name, F.qs("portfolio") || pfs[0].id);
    scen.library.forEach((s) => $("#sc-list").appendChild(el("label", {}, el("input", { type: "checkbox", value: s.key, checked: true }), s.label)));
    F.options($("#cs-sym"), assets.filter((a) => a.as_of), "symbol", (a) => a.symbol);
    $("#cs-add").addEventListener("click", () => { custom.push([$("#cs-sym").value, Number($("#cs-shock").value) / 100]); $("#cs-list").textContent = "Custom: " + custom.map(([s, v]) => `${s} ${fmt.spct(v, 1)}`).join(", "); });
    $("#risk-form").addEventListener("submit", compute);
    $("#sc-run").addEventListener("click", stress);
    $("#r-report").addEventListener("click", (e) => F.busy(e.currentTarget, async () => { const r = await F.post(`/api/v1/risk/${$("#pf").value}/reports`, { confidence: Number($("#r-conf").value), horizon: Number($("#r-h").value), lookback: Number($("#r-lb").value) }); F.toast(`Risk report #${r.id} stored`, "ok"); reports(); }));
    F.mount($("#r-export"), F.exportButtons("risk", () => ({ portfolio_id: $("#pf").value, confidence: Number($("#r-conf").value) })));
    if (!F.can("risk:run")) { ["#r-report", "#sc-run"].forEach((s) => { $(s).disabled = true; $(s).title = "Requires risk:run"; }); }
    $("#tab-credit").addEventListener("shown.bs.tab", credit);
    $("#tab-reports").addEventListener("shown.bs.tab", reports);
    $("#cr-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy(e.submitter || $("#cr-form button"), async () => {
      await F.task("/api/v1/ml/train", { task: "credit_pd", algorithm: $("#cr-alg").value, lgd: Number($("#cr-lgd").value) / 100, ccf: Number($("#cr-ccf").value) / 100 });
      F.toast("PD model trained and exposures re-scored", "ok"); credit(); }); });
    if (!F.can("ml:train")) F.$$("#cr-form button").forEach((b) => { b.disabled = true; b.title = "Requires ml:train"; });
    if (pfs.length) compute();
  }
  F.ready(init);
})();
