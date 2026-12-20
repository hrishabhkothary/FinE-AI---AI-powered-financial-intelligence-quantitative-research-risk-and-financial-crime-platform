/* Market Intelligence: instruments, price history with moving averages, volume, macro series, SEC fundamentals, correlation. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let current = null, rangeDays = 1095;

  async function loadAsset(sym) {
    current = sym;
    await F.guard($("#details"), async () => {
      const start = new Date(Date.now() - (rangeDays + 320) * 864e5).toISOString().slice(0, 10);
      const d = await F.post("/api/v1/market/indicators", { symbol: sym, start, indicators: [{ name: "sma", window: 50 }, { name: "sma", window: 200 }] });
      const cut = Math.max(0, d.dates.length - Math.round(rangeDays * 252 / 365));
      const labels = d.dates.slice(cut);
      F.lineChart(F.canvas("px", "lg"), labels, [{ label: sym + " close", data: d.close.slice(cut) },
        { label: "SMA 50", data: (d.indicators.sma_50 || []).slice(cut), width: 1.5 }, { label: "SMA 200", data: (d.indicators.sma_200 || []).slice(cut), width: 1.5 }], { tip: fmt.price });
      F.tableToggle($("#px-tbl"), F.canvas("px", "lg"), fmt.price);
      $("#px-title").textContent = `Price history - ${sym}`;
      F.mount($("#px-foot"), F.sourceLine(d));
      if (d.volume) { F.barChart(F.canvas("vol", "sm"), labels, [{ label: "Volume", data: d.volume.slice(cut) }], { y: "num0", tip: fmt.compact }); F.tableToggle($("#vol-tbl"), F.canvas("vol", "sm"), fmt.compact); }
      else F.mount($("#vol"), el("div", { class: "state", text: `${sym}: this provider supplies no volume data.` }));
      const a = (window.__assets || []).find((x) => x.symbol === sym) || {};
      F.kv($("#details"), [["Name", a.name], ["Asset class", a.asset_class], ["Sector (project label)", a.sector], ["Currency", a.currency],
        ["Last close (raw)", fmt.price(a.last)], ["Last close (adjusted)", fmt.price(a.last_adjusted)], ["1D / 1M / YTD", `${fmt.spct(a.change_1d)} / ${fmt.spct(a.change_1m)} / ${fmt.spct(a.change_ytd)}`],
        ["52-week range", `${fmt.price(a.low_52w)} - ${fmt.price(a.high_52w)}`], ["20-day volatility (ann.)", fmt.pct(a.volatility_20d)],
        ["Observations stored", fmt.int(a.observations)], ["Provider symbol", a.provider_symbol], ["Source", a.source], ["Timeliness", a.timeliness],
        ["Data nature", F.nature(a.data_nature)], ["As of", fmt.date(a.as_of)], ["Retrieved", fmt.dt(a.retrieved_at)], ["Investable", a.investable ? "yes" : "no (index / reference series)"]]);
      return true;
    }, "Loading " + sym + "...");
  }

  function rangeButtons() {
    const seg = el("div", { class: "seg", role: "group", "aria-label": "Range" });
    [["6M", 182], ["1Y", 365], ["3Y", 1095], ["5Y", 1826], ["10Y", 3650]].forEach(([l, d]) => {
      const b = el("button", { type: "button", text: l, class: d === rangeDays ? "on" : "" });
      b.addEventListener("click", () => { rangeDays = d; F.$$("button", seg).forEach((x) => x.classList.toggle("on", x === b)); if (current) loadAsset(current); });
      seg.appendChild(b);
    });
    $("#px-actions").prepend(seg);
  }

  async function assets() {
    const rows = await F.guard($("#assets"), () => F.get("/api/v1/market/assets"));
    if (!rows) return;
    window.__assets = rows;
    F.table($("#assets"), [{ key: "symbol", label: "Symbol" }, { key: "name", label: "Name" }, { key: "asset_class", label: "Class" },
      { key: "last", label: "Last", num: true, fmt: fmt.price }, { key: "change_1d", label: "1D", num: true, render: (r) => F.signed(r.change_1d) },
      { key: "change_1m", label: "1M", num: true, render: (r) => F.signed(r.change_1m) }, { key: "change_ytd", label: "YTD", num: true, render: (r) => F.signed(r.change_ytd) },
      { key: "volatility_20d", label: "Vol 20d", num: true, fmt: (v) => fmt.pct(v, 1) }, { key: "as_of", label: "As of", fmt: fmt.date },
      { key: "source", label: "Source" }, { key: "data_nature", label: "Nature", render: (r) => r.as_of ? F.nature(r.data_nature) : F.badge("no data", "b-warning") }],
    rows, { onRow: (r) => r.as_of ? loadAsset(r.symbol) : F.toast(r.symbol + " has no stored prices (see Data Sources).", "err") });
    const first = F.qs("symbol") || (rows.find((r) => r.symbol === "VTI" && r.as_of) || rows.find((r) => r.as_of) || {}).symbol;
    if (first) loadAsset(first);
    const inv = rows.filter((r) => r.investable && r.as_of).map((r) => r.symbol);
    if (inv.length >= 2) F.guard($("#corr"), async () => { const c = await F.get("/api/v1/market/correlation?lookback=252&symbols=" + inv.join(",")); F.heatTable($("#corr"), c.labels, c.matrix); F.mount($("#corr-foot"), el("div", { class: "cardf-f", text: `${c.observations} aligned daily returns, ${fmt.date(c.period && c.period[0])} to ${fmt.date(c.period && c.period[1])}` })); return true; });
    else F.empty($("#corr"), "Need at least two instruments with data.");
  }

  async function macro() {
    const list = await F.guard($("#macrotiles"), () => F.get("/api/v1/macro/series"));
    if (!list) return;
    const loaded = list.filter((s) => s.observations > 0);
    F.table($("#macrotiles"), [{ key: "title", label: "Series" }, { key: "last_value", label: "Latest", num: true, fmt: (v) => fmt.num(v, 3) },
      { key: "units", label: "Units" }, { key: "as_of", label: "As of", fmt: fmt.date }, { key: "source", label: "Source" }], loaded, { empty: "No macro data loaded.", scroll: true });
    if (!loaded.length) { F.empty($("#macro"), "No macro data loaded."); return; }
    const sel = el("select", { class: "form-select form-select-sm", style: "width:auto", "aria-label": "Macro series" });
    F.options(sel, loaded, "code", (s) => s.title, "UST_10Y");
    $("#macro-actions").prepend(sel);
    async function draw() {
      const h = await F.get("/api/v1/macro/series/" + sel.value);
      $("#macro-title").textContent = h.title;
      F.lineChart(F.canvas("macro", ""), h.dates, [{ label: h.title, data: h.values }], { tip: (v) => fmt.num(v, 3) + " " + (h.units || "") });
      F.tableToggle($("#macro-tbl"), F.canvas("macro", ""), (v) => fmt.num(v, 3));
      F.mount($("#macro-foot"), F.sourceLine({ source: h.source, as_of: h.as_of }));
    }
    sel.addEventListener("change", draw); draw();
  }

  async function company() {
    const list = await F.guard($("#company"), () => F.get("/api/v1/companies"));
    if (!list) return;
    if (!list.length) { F.empty($("#company"), "No SEC fundamentals loaded (Data Sources -> Refresh SEC fundamentals)."); F.empty($("#qrev"), "No data."); return; }
    const sel = el("select", { class: "form-select form-select-sm", style: "width:auto", "aria-label": "Company" });
    F.options(sel, list, "ticker", (c) => `${c.ticker} - ${c.name}`, F.qs("company") || "AAPL");
    $("#company-actions").prepend(sel);
    async function draw() {
      const f = await F.get("/api/v1/companies/" + sel.value + "/fundamentals");
      const box = $("#company"); F.clear(box);
      box.appendChild(el("div", { class: "small-note mb-2", text: `${f.name} - CIK ${f.cik} - ${f.sic_description || ""} - ${f.exchanges || ""}` }));
      const t = el("div"); box.appendChild(t);
      F.table(t, [{ key: "year", label: "Calendar year", sort: false }, { key: "Revenue", label: "Revenue", num: true, fmt: fmt.compact },
        { key: "NetIncome", label: "Net income", num: true, fmt: fmt.compact }, { key: "net_margin", label: "Net margin", num: true, fmt: (v) => fmt.pct(v, 1) },
        { key: "operating_margin", label: "Op. margin", num: true, fmt: (v) => fmt.pct(v, 1) }, { key: "return_on_equity", label: "ROE", num: true, fmt: (v) => fmt.pct(v, 1) },
        { key: "liabilities_to_equity", label: "Liab./equity", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "revenue_growth", label: "Rev. growth", num: true, render: (r) => F.signed(r.revenue_growth, (v) => fmt.spct(v, 1)) },
        { key: "EPSDiluted", label: "EPS (dil.)", num: true, fmt: (v) => fmt.num(v, 2) }], f.annual.slice().reverse(), { empty: "No calendar-year facts." });
      box.appendChild(el("div", { class: "small-note mt-2", text: f.notes + (f.latest_filing ? ` Latest annual fact from ${f.latest_filing.form} filed ${fmt.date(f.latest_filing.filed)}.` : "") }));
      F.mount($("#company-foot"), F.sourceLine({ source: f.source, as_of: f.fetched_at, data_nature: "genuine_public" }));
      if (f.quarterly_revenue.length) { F.barChart(F.canvas("qrev", "sm"), f.quarterly_revenue.map((q) => q.frame), [{ label: "Revenue", data: f.quarterly_revenue.map((q) => q.value) }], { y: "money", tip: fmt.compact }); F.tableToggle($("#qrev-tbl"), F.canvas("qrev", "sm"), fmt.compact); }
      else F.empty($("#qrev"), "No quarterly revenue frames for this company.");
    }
    sel.addEventListener("change", draw); draw();
  }

  F.ready(() => { rangeButtons(); assets(); macro(); company(); });
})();
