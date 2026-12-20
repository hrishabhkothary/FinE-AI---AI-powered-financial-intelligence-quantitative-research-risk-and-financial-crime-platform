/* Quant Research: indicator lab (server-computed causal indicators), signal scanner, factor snapshot. */
(function () {
  const F = FINE, { el, $, fmt } = F;

  async function compute(e) {
    if (e) e.preventDefault();
    const sym = $("#ind-sym").value, fast = +$("#ind-fast").value, slow = +$("#ind-slow").value, bbw = +$("#ind-bb").value, rp = +$("#ind-rsi").value;
    const specs = [{ name: "sma", window: fast }, { name: "sma", window: slow }, { name: "bollinger", window: bbw, num_std: 2 }, { name: "rsi", period: rp },
      { name: "macd" }, { name: "hist_vol", window: 20 }, { name: "atr", period: 14 }, { name: "momentum", window: 63 }, { name: "obv" }];
    await F.busy($("#ind-run"), async () => {
      const d = await F.post("/api/v1/market/indicators", { symbol: sym, start: $("#ind-start").value || undefined, indicators: specs });
      const I = d.indicators, L = d.dates;
      F.lineChart(F.canvas("ipx", "lg"), L, [{ label: "Close", data: d.close }, { label: `SMA ${fast}`, data: I["sma_" + fast], width: 1.5 },
        { label: `SMA ${slow}`, data: I["sma_" + slow], width: 1.5 }, { label: "Bollinger upper", data: I.bb_upper, width: 1, dash: [4, 3], color: "#9aa4b2" },
        { label: "Bollinger lower", data: I.bb_lower, width: 1, dash: [4, 3], color: "#9aa4b2" }], { tip: fmt.price });
      F.tableToggle($("#ipx-tbl"), F.canvas("ipx", "lg"), fmt.price);
      $("#ipx-title").textContent = `${d.symbol} - price with moving averages and Bollinger Bands`;
      F.mount($("#ipx-foot"), F.sourceLine(d));
      F.lineChart(F.canvas("rsi", "sm"), L, [{ label: "RSI", data: I.rsi }, { label: "70", data: L.map(() => 70), width: 1, dash: [3, 3], color: "#9aa4b2" },
        { label: "30", data: L.map(() => 30), width: 1, dash: [3, 3], color: "#9aa4b2" }], { yMin: 0, yMax: 100, tip: (v) => fmt.num(v, 1) });
      F.tableToggle($("#rsi-tbl"), F.canvas("rsi", "sm"), (v) => fmt.num(v, 1));
      const h = I.macd_histogram || [];
      F.barChart(F.canvas("macd", "sm"), L, [{ label: "MACD histogram", data: h, colors: h.map((v) => (v || 0) >= 0 ? "#2370cd" : "#dc3c3d") }], { tip: (v) => fmt.num(v, 3) });
      F.tableToggle($("#macd-tbl"), F.canvas("macd", "sm"), (v) => fmt.num(v, 3));
      F.lineChart(F.canvas("hv", "sm"), L, [{ label: "20-day historical volatility", data: I.hist_vol }], { y: "pct", tip: (v) => fmt.pct(v, 1) });
      F.tableToggle($("#hv-tbl"), F.canvas("hv", "sm"), (v) => fmt.pct(v, 1));
      F.lineChart(F.canvas("mom", "sm"), L, [{ label: "63-day momentum", data: I.momentum, fill: true }], { y: "pct", tip: (v) => fmt.spct(v, 1) });
      F.tableToggle($("#mom-tbl"), F.canvas("mom", "sm"), (v) => fmt.spct(v, 1));
      const notes = [];
      if (I.atr) { const last = I.atr.filter((x) => x != null).pop(); notes.push(el("div", { class: "notice" }, `ATR(14) latest: ${fmt.price(last)} (price units; computed from genuine high/low data). OBV latest: ${fmt.compact((I.obv || []).filter((x) => x != null).pop())}.`)); }
      d.unavailable.forEach((u) => notes.push(el("div", { class: "notice warn" }, `${u.indicator.toUpperCase()} not available for ${d.symbol}: ${u.reason}.`)));
      F.mount($("#ind-unavail"), notes);
    });
  }

  async function init() {
    const assets = await F.get("/api/v1/market/assets");
    const withData = assets.filter((a) => a.as_of);
    F.options($("#ind-sym"), withData, "symbol", (a) => `${a.symbol} - ${a.name}`, F.qs("symbol") || "AAPL");
    $("#ind-start").value = new Date(Date.now() - 2 * 365 * 864e5).toISOString().slice(0, 10);
    $("#ind-form").addEventListener("submit", compute);
    if (withData.length) compute();
    F.guard($("#scan"), async () => {
      const rows = await F.get("/api/v1/market/signals");
      F.table($("#scan"), [{ key: "symbol", label: "Instrument" }, { key: "close", label: "Close", num: true, fmt: fmt.price },
        { key: "rsi_14", label: "RSI 14", num: true, fmt: (v) => fmt.num(v, 1) }, { key: "trend", label: "Trend (50 vs 200)", render: (r) => F.badge(r.trend, r.trend === "up" ? "b-good" : "b-neutral") },
        { key: "percent_b", label: "%B", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "vol_20d", label: "Vol 20d", num: true, fmt: (v) => fmt.pct(v, 1) },
        { key: "vol_zscore", label: "Vol z", num: true, fmt: (v) => fmt.num(v, 2) },
        { key: "signals", label: "Signals", sort: false, render: (r) => r.signals.length ? el("span", {}, r.signals.map((s) => F.badge(s, "b-info"))) : "none" },
        { key: "as_of", label: "As of", fmt: fmt.date }], rows, { empty: "Needs at least 210 observations per instrument." });
      return true;
    });
    F.guard($("#factors"), async () => {
      const rows = await F.get("/api/v1/market/factors");
      F.table($("#factors"), [{ key: "symbol", label: "Instrument" }, { key: "momentum_126d", label: "Momentum 126d", num: true, fmt: (v) => fmt.spct(v, 1) },
        { key: "momentum_126d_z", label: "Momentum z", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "volatility_63d", label: "Volatility 63d", num: true, fmt: (v) => fmt.pct(v, 1) },
        { key: "volatility_63d_z", label: "Volatility z", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "above_trend", label: "Above 200d", fmt: fmt.bool },
        { key: "composite", label: "Composite", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "as_of", label: "As of", fmt: fmt.date }], rows);
      return true;
    });
  }
  F.ready(init);
})();
