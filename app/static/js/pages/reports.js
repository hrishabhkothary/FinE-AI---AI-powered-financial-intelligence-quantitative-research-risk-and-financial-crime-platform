/* Reports & Exports: generate PDF/CSV/JSON reports from stored or computed data and download them. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  const PARAMS = { portfolio: ["portfolio"], risk: ["portfolio"], stress: ["portfolio"], backtest: ["run"], model: ["model"], aml_case: ["case"], executive: ["portfolio"] };

  async function lists() {
    const safe = async (u) => { try { return await F.get(u); } catch (e) { return []; } };
    const [pf, runs, models, cases] = await Promise.all([safe("/api/v1/portfolios"), F.can("market:read") ? F.getPage("/api/v1/backtests?per_page=100").then((r) => r.data).catch(() => []) : [],
      F.can("ml:read") ? safe("/api/v1/ml/models") : [], F.can("cases:read") ? F.getPage("/api/v1/cases?per_page=100").then((r) => r.data).catch(() => []) : []]);
    F.options($("#rp-portfolio"), pf, "id", (p) => p.name);
    F.options($("#rp-run"), runs, "id", (r) => `#${r.id} ${r.name}`);
    F.options($("#rp-model"), models, "id", (m) => `#${m.id} ${m.task_label} - ${m.subject} (${m.algorithm} v${m.version})`);
    F.options($("#rp-case"), cases, "id", (c) => `${c.case_ref} - ${c.title}`);
  }

  function onType() {
    const need = PARAMS[$("#rep-type").value] || [];
    ["portfolio", "run", "model", "case"].forEach((p) => $("#p-" + p).classList.toggle("hidden", !need.includes(p)));
  }

  async function artifacts(p) {
    const res = await F.guard($("#artifacts"), () => F.getPage(`/api/v1/reports?page=${p || 1}&per_page=25`));
    if (!res) return;
    F.table($("#artifacts"), [{ key: "created_at", label: "Created", fmt: fmt.dt }, { key: "title", label: "Report" }, { key: "type", label: "Type" },
      { key: "format", label: "Format", render: (r) => F.badge(r.format.toUpperCase(), "b-info") }, { key: "size_bytes", label: "Size", num: true, fmt: (v) => fmt.compact(v) + "B" },
      { key: "created_by", label: "By" }, { key: "sha256", label: "SHA-256", render: (r) => el("span", { class: "mono", title: r.sha256, text: (r.sha256 || "").slice(0, 12) + "..." }) },
      { key: "download_url", label: "", sort: false, render: (r) => el("a", { href: r.download_url, text: "download" }) }], res.data, { empty: "No reports generated yet." });
    F.pager($("#artifacts"), res.meta, artifacts);
  }

  F.ready(async () => {
    const types = await F.get("/api/v1/reports/types");
    F.options($("#rep-type"), types, "type", (t) => t.title + (t.allowed ? "" : " (no permission)"));
    F.$$("#rep-type option").forEach((o, i) => { o.disabled = !types[i].allowed; });
    $("#rep-type").addEventListener("change", onType); onType();
    await lists();
    if (!F.can("reports:generate")) { $("#rep-run").disabled = true; $("#rep-run").title = "Requires reports:generate"; }
    $("#rep-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#rep-run"), async () => {
      const type = $("#rep-type").value, need = PARAMS[type] || [], params = {};
      if (need.includes("portfolio")) params.portfolio_id = Number($("#rp-portfolio").value) || undefined;
      if (need.includes("run")) params.run_id = Number($("#rp-run").value);
      if (need.includes("model")) params.model_id = Number($("#rp-model").value);
      if (need.includes("case")) params.case_id = Number($("#rp-case").value);
      await F.report(type, $("#rep-fmt").value, params); artifacts(1); }); });
    artifacts(1);
  });
})();
