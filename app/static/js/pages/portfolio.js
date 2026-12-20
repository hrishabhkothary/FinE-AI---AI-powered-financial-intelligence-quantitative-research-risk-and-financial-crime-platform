/* Portfolio Management: holdings, P&L, performance vs benchmark, allocation, trades and paper trading. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let list = [], pid = null, current = null;

  async function load(id) {
    pid = id;
    const snap = await F.guard($("#holdings"), () => F.get("/api/v1/portfolios/" + id));
    if (!snap) return;
    current = snap;
    const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value" }, v), el("div", { class: "tile-meta", text: m || "" }));
    F.mount($("#kpis"), [t("Total value", fmt.money(snap.total_value), "prices as of " + fmt.date(snap.as_of)), t("Market value", fmt.money(snap.market_value), snap.holdings.length + " positions"),
      t("Cash", fmt.money(snap.cash_balance), snap.portfolio.type === "paper" ? "simulated paper cash" : "model portfolio (no cash ledger)"),
      t("Unrealised P&L", F.signed(snap.unrealized_pnl, (v) => fmt.money(v)), "vs cost " + fmt.money(snap.cost_basis)), t("Realised P&L", F.signed(snap.realized_pnl, (v) => fmt.money(v)), "average-cost method"),
      t("Day P&L (est.)", F.signed(snap.day_pnl_estimate, (v) => fmt.money(v)), "from each asset's last 1-day change"),
      t("Concentration", fmt.pct((snap.concentration || {}).top1, 1), "largest position; effective N " + fmt.num((snap.concentration || {}).effective_n, 1))]);
    F.mount($("#warnings"), snap.warnings.map((w) => el("div", { class: "notice warn", text: w })));
    F.table($("#holdings"), [{ key: "symbol", label: "Symbol" }, { key: "name", label: "Name" }, { key: "quantity", label: "Quantity", num: true, fmt: (v) => fmt.num(v, 4) },
      { key: "avg_cost", label: "Avg cost", num: true, fmt: fmt.price }, { key: "last_price", label: "Last", num: true, fmt: fmt.price },
      { key: "market_value", label: "Value", num: true, fmt: (v) => fmt.money(v) }, { key: "weight", label: "Weight", num: true, fmt: (v) => fmt.pct(v, 1) },
      { key: "unrealized_pnl", label: "Unreal. P&L", num: true, render: (r) => F.signed(r.unrealized_pnl, (v) => fmt.money(v)) },
      { key: "unrealized_pct", label: "Unreal. %", num: true, render: (r) => F.signed(r.unrealized_pct) }, { key: "realized_pnl", label: "Realised", num: true, fmt: (v) => fmt.money(v) },
      { key: "change_1d", label: "1D", num: true, render: (r) => F.signed(r.change_1d) }, { key: "as_of", label: "As of", fmt: fmt.date },
      { key: "data_nature", label: "Nature", render: (r) => F.nature(r.data_nature) }], snap.holdings, { empty: "No open positions. Record a trade below." });
    F.mount($("#holdings-foot"), el("div", { class: "cardf-f", text: snap.valuation_basis }));
    const alloc = snap.allocation;
    const bars = (id, rows) => { if (!rows.length) return F.empty($("#" + id), "No positions."); F.barChart(F.canvas(id, "sm"), rows.map((a) => a.name), [{ label: "Weight", data: rows.map((a) => a.weight) }], { horizontal: true, y: "pct", tip: (v) => fmt.pct(v) }); F.tableToggle($("#" + id + "-tbl"), F.canvas(id, "sm"), (v) => fmt.pct(v)); };
    bars("ac", alloc.asset_class); bars("sec", alloc.sector);
    const isPaper = snap.portfolio.type === "paper";
    $("#trade-mode").textContent = isPaper ? "Paper trading - simulated fill at the latest stored close; no real order is placed" : "Model portfolio - enter historical or hypothetical trades";
    ["#tr-date", "#tr-price"].forEach((s) => { $(s).closest("div").classList.toggle("hidden", isPaper); });
    $("#trade-note").textContent = isPaper ? "Paper fills use the latest end-of-day adjusted close and debit the simulated cash balance." : "Leave the price blank to use the stored adjusted close on (or before) the trade date. Sells may not exceed the position.";
    F.mount($("#pf-export"), F.exportButtons("portfolio", () => ({ portfolio_id: pid })));
    perf(); trades(); corr();
  }

  async function perf() {
    const d = await F.guard($("#periods"), () => F.get(`/api/v1/portfolios/${pid}/performance`));
    if (!d) return;
    if (!d.dates || !d.dates.length) { F.empty($("#periods"), d.message || "No history."); F.empty($("#perf"), d.message || "No history."); F.empty($("#pdd"), ""); return; }
    const series = [{ label: current.portfolio.name, data: d.index }];
    if (d.benchmark) series.push({ label: "Benchmark " + d.benchmark.symbol, data: d.benchmark.index });
    F.lineChart(F.canvas("perf", ""), d.dates, series, { tip: (v) => fmt.num(v, 2) });
    F.tableToggle($("#perf-tbl"), F.canvas("perf", ""), (v) => fmt.num(v, 2));
    F.lineChart(F.canvas("pdd", "sm"), d.dates, [{ label: "Drawdown", data: d.drawdown, fill: true, color: F.STATUS.critical, fillColor: "rgba(220,60,61,.12)" }], { y: "pct", tip: (v) => fmt.pct(v) });
    F.tableToggle($("#pdd-tbl"), F.canvas("pdd", "sm"), (v) => fmt.pct(v));
    const br = (d.benchmark || {}).period_returns || {};
    const rows = ["1D", "1W", "1M", "3M", "YTD", "1Y", "since_inception"].map((k) => ({ p: k.replace("_", " "), a: d.period_returns[k], b: br[k] }));
    const box = F.clear($("#periods")); const t = el("div"); box.appendChild(t);
    F.table(t, [{ key: "p", label: "Period", sort: false }, { key: "a", label: "Portfolio", num: true, sort: false, render: (r) => F.signed(r.a) }, { key: "b", label: "Benchmark", num: true, sort: false, render: (r) => F.signed(r.b) }], rows);
    if (d.relative) { const k = el("div", { class: "mt-2" }); box.appendChild(k); F.kv(k, [["Beta", fmt.num(d.relative.beta, 3)], ["Alpha (ann.)", fmt.pct(d.relative.alpha_annualized)], ["Correlation", fmt.num(d.relative.correlation, 3)], ["Tracking error", fmt.pct(d.relative.tracking_error)], ["Information ratio", fmt.num(d.relative.information_ratio, 3)]]); }
    box.appendChild(el("div", { class: "small-note mt-2", text: d.method }));
  }

  async function trades() {
    const rows = await F.guard($("#blotter"), () => F.get(`/api/v1/portfolios/${pid}/trades`));
    if (!rows) return;
    F.table($("#blotter"), [{ key: "trade_date", label: "Date", fmt: fmt.date }, { key: "symbol", label: "Symbol" }, { key: "side", label: "Side", render: (r) => F.badge(r.side, r.side === "BUY" ? "b-info" : "b-warning") },
      { key: "quantity", label: "Qty", num: true, fmt: (v) => fmt.num(v, 4) }, { key: "price", label: "Price", num: true, fmt: fmt.price }, { key: "fees", label: "Fees", num: true, fmt: (v) => fmt.money(v, 2) },
      { key: "paper", label: "Type", render: (r) => r.paper ? F.badge("paper", "b-fixture") : F.badge("model", "b-neutral") }, { key: "price_source", label: "Price source" },
      { key: "_x", label: "", sort: false, render: (r) => r.paper || !F.can("portfolio:write") ? "" : el("button", { class: "btn btn-sm btn-link text-danger p-0", text: "delete", onclick: async (e) => { e.stopPropagation(); if (!confirm("Delete this trade? Holdings will be re-derived.")) return; try { await F.api("DELETE", `/api/v1/portfolios/${pid}/trades/${r.id}`); F.toast("Trade deleted", "ok"); load(pid); } catch (err) { F.toast(err.message, "err"); } } }) }],
    rows, { scroll: true, empty: "No trades yet." });
  }

  async function corr() {
    if (!current.holdings.length || current.holdings.length < 2) return F.empty($("#corr"), "Needs at least two positions.");
    F.guard($("#corr"), async () => { const c = await F.get(`/api/v1/portfolios/${pid}/correlation`); F.heatTable($("#corr"), c.labels, c.matrix); return true; });
  }

  async function refreshList(selectId) {
    list = await F.get("/api/v1/portfolios");
    if (!list.length) { F.mount($("#pf"), el("option", { text: "No portfolios - create one" })); F.empty($("#holdings"), "Create a portfolio to begin."); return; }
    F.options($("#pf"), list, "id", (p) => `${p.name} (${p.type})`, selectId || F.qs("id") || list[0].id);
    load($("#pf").value);
  }

  async function init() {
    const assets = await F.get("/api/v1/market/assets?investable=1");
    const tradable = assets.filter((a) => a.as_of);
    F.options($("#tr-sym"), tradable, "symbol", (a) => `${a.symbol} - ${a.name}`);
    F.options($("#np-bench"), assets.filter((a) => a.as_of), "symbol", (a) => a.symbol, "VTI");
    $("#pf").addEventListener("change", (e) => load(e.target.value));
    $("#pf-new").addEventListener("click", () => $("#pf-new-box").classList.toggle("hidden"));
    $("#pf-archive").addEventListener("click", async () => { if (!pid || !confirm("Archive this portfolio? It will be hidden from lists.")) return; await F.api("DELETE", "/api/v1/portfolios/" + pid); F.toast("Portfolio archived", "ok"); refreshList(); });
    $("#pf-new-form").addEventListener("submit", async (e) => { e.preventDefault(); try { const p = await F.post("/api/v1/portfolios", { name: $("#np-name").value, portfolio_type: $("#np-type").value, initial_cash: Number($("#np-cash").value || 0), benchmark: $("#np-bench").value }); F.toast("Portfolio created", "ok"); $("#pf-new-box").classList.add("hidden"); refreshList(p.id); } catch (err) { F.toast(err.message, "err"); } });
    $("#trade-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#tr-submit"), async () => {
      const paper = current && current.portfolio.type === "paper";
      const body = { symbol: $("#tr-sym").value, side: $("#tr-side").value, quantity: Number($("#tr-qty").value), fees: Number($("#tr-fees").value || 0), paper };
      if (!paper) { if ($("#tr-date").value) body.trade_date = $("#tr-date").value; if ($("#tr-price").value) body.price = Number($("#tr-price").value); }
      const r = await F.post(`/api/v1/portfolios/${pid}/trades`, body);
      F.toast(`${r.side} ${fmt.num(r.quantity, 4)} ${r.symbol} @ ${fmt.price(r.price)} recorded`, "ok"); load(pid); }); });
    if (!F.can("portfolio:write")) { ["#pf-new", "#pf-archive", "#tr-submit"].forEach((s) => { $(s).disabled = true; $(s).title = "Requires portfolio:write"; }); }
    refreshList();
  }
  F.ready(init);
})();
