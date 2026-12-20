/* Portfolio Optimization: constrained allocation, efficient frontier and portfolio creation. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let last = null;

  function render(r) {
    last = r;
    $("#opt-result").classList.remove("hidden");
    const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value", text: v }), el("div", { class: "tile-meta", text: m || "" }));
    F.mount($("#opt-kpis"), [t("Expected return (hist.)", fmt.pct(r.expected_return), "annualised sample mean"), t("Volatility", fmt.pct(r.volatility), "annualised"),
      t("Sharpe ratio", fmt.num(r.sharpe, 2), "rf " + fmt.pct(r.risk_free_source.rate) + " (" + r.risk_free_source.source + ")"),
      t("Observations", fmt.int(r.observations), fmt.date(r.period[0]) + " to " + fmt.date(r.period[1]))]);
    const syms = Object.keys(r.weights);
    F.barChart(F.canvas("w", ""), syms, [{ label: "Weight", data: syms.map((s) => r.weights[s]) }], { y: "pct", tip: (v) => fmt.pct(v, 1) });
    F.tableToggle($("#w-tbl"), F.canvas("w", ""), (v) => fmt.pct(v, 1));
    F.scatterChart(F.canvas("ef", ""), [
      { label: "Efficient frontier", line: true, color: F.SERIES[0], data: r.frontier.map((p) => ({ x: p.volatility, y: p.expected_return })) },
      { label: "Individual assets", color: F.SERIES[1], data: r.assets.map((a) => ({ x: a.volatility, y: a.expected_return, label: a.symbol })) },
      { label: "Selected portfolio", color: F.SERIES[2], radius: 8, data: [{ x: r.volatility, y: r.expected_return, label: r.method }] }],
    { x: "pct", y: "pct", xLabel: "Annualised volatility", yLabel: "Expected return (historical)", tipX: (v) => fmt.pct(v, 1), tipY: (v) => fmt.pct(v, 1) });
    F.tableToggle($("#ef-tbl"), F.canvas("ef", ""), (v) => fmt.pct(v, 2));
    F.table($("#stats"), [{ key: "symbol", label: "Asset" }, { key: "weight", label: "Weight", num: true, fmt: (v) => fmt.pct(v, 1) },
      { key: "expected_return", label: "Exp. return", num: true, fmt: fmt.pct }, { key: "volatility", label: "Volatility", num: true, fmt: fmt.pct },
      { key: "risk_contribution", label: "Share of risk", num: true, fmt: (v) => fmt.pct(v, 1) },
      { key: "_n", label: "Data", sort: false, render: (a) => { const d = r.data[a.symbol] || {}; return el("span", {}, F.nature(d.data_nature), " ", fmt.date(d.as_of)); } }], r.assets);
    F.mount($("#assume"), el("ul", {}, r.assumptions.map((a) => el("li", { text: a }))));
    $("#mk-name").value = `${r.method.replace("_", " ")} portfolio`;
  }

  async function init() {
    const assets = (await F.get("/api/v1/market/assets?investable=1")).filter((a) => a.as_of);
    const box = $("#opt-assets");
    assets.forEach((a) => box.appendChild(el("label", {}, el("input", { type: "checkbox", value: a.symbol, checked: true }), `${a.symbol}`)));
    try { const m = await F.get("/api/v1/macro/highlights"); if (m.UST_3M) $("#opt-rf").value = m.UST_3M.value.toFixed(2); } catch (e) { /* risk-free stays blank -> server default */ }
    $("#opt-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#opt-run"), async () => {
      const symbols = F.$$("input:checked", box).map((c) => c.value);
      const body = { symbols, method: $("#opt-method").value, min_weight: Number($("#opt-min").value) / 100, max_weight: Number($("#opt-max").value) / 100,
        lookback: Number($("#opt-lb").value), shrinkage: Number($("#opt-shr").value) / 100 };
      if ($("#opt-rf").value !== "") body.risk_free = Number($("#opt-rf").value) / 100;
      render(await F.post("/api/v1/optimize", body)); }); });
    $("#mk-form").addEventListener("submit", async (e) => { e.preventDefault(); if (!last) return;
      try { const p = await F.post("/api/v1/optimize/create-portfolio", { name: $("#mk-name").value, weights: last.weights, capital: Number($("#mk-cap").value) });
        F.toast("Portfolio created", "ok"); location.href = "/portfolio?id=" + p.id; } catch (err) { F.toast(err.message, "err"); } });
    if (!F.can("portfolio:write")) F.$$("#mk-form button").forEach((b) => { b.disabled = true; b.title = "Requires portfolio:write"; });
  }
  F.ready(init);
})();
