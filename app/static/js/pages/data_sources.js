/* Data Sources: registry with provenance/licence/freshness, health checks, refresh jobs, CSV uploads and quality reports. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let jpage = 1;
  const ACTIONS = [["market", "Refresh market prices"], ["macro", "Refresh macro data"], ["fundamentals", "Refresh SEC fundamentals"], ["sanctions", "Load OFAC SDN list"],
    ["german_credit", "Load German Credit (bundled)"], ["synthetic_transactions", "Generate synthetic transactions"], ["creditcard", "Download ULB credit-card fraud data (151 MB)"]];

  async function registry() {
    const rows = await F.guard($("#registry"), () => F.get("/api/v1/data/sources"));
    if (!rows) return;
    F.table($("#registry"), [{ key: "name", label: "Source" }, { key: "category", label: "Category" }, { key: "data_nature", label: "Nature", render: (r) => F.nature(r.data_nature) },
      { key: "timeliness", label: "Timeliness", fmt: (v) => (v || "").replace(/_/g, "-") },
      { key: "key_configured", label: "Credentials", render: (r) => !r.key_env_var ? F.badge("none needed", "b-neutral") : r.key_configured ? F.badge(r.key_env_var + " set", "b-good") : F.badge(r.key_env_var + (r.requires_key ? " required" : " optional"), r.requires_key ? "b-warning" : "b-neutral") },
      { key: "last_success_at", label: "Last success", fmt: fmt.dt }, { key: "last_status", label: "Last job", render: (r) => r.last_status ? F.status(r.last_status) : "\u2014" },
      { key: "record_count", label: "Records", num: true, fmt: fmt.int },
      { key: "health_status", label: "Health", render: (r) => el("span", {}, r.health_status ? F.status(r.health_status) : "", " ",
        el("button", { class: "btn btn-sm btn-link p-0", type: "button", text: "check", onclick: async (e) => { e.stopPropagation(); const b = e.currentTarget; b.textContent = "..."; try { const h = await F.post(`/api/v1/data/sources/${r.key}/health`); F.toast(`${r.name}: ${h.status} (${h.latency_ms ?? "-"} ms) ${h.message || ""}`, h.status === "healthy" ? "ok" : "err"); registry(); } catch (err) { F.toast(err.message, "err"); b.textContent = "check"; } } })) }],
    rows, { onRow: detail });
  }

  function detail(r) {
    F.mount($("#src-detail"), el("section", { class: "cardf detail-panel" }, el("div", { class: "cardf-h" }, el("h2", { text: r.name }), F.nature(r.data_nature)),
      el("div", { class: "cardf-b", id: "src-kv" })));
    F.kv($("#src-kv"), [["Provider", r.provider], ["Description", r.description], ["Official URL", r.url ? el("a", { href: r.url, target: "_blank", rel: "noopener noreferrer", text: r.url }) : "\u2014"],
      ["Licence / terms", r.license], ["Access method", r.access_method], ["Credentials", r.key_env_var ? `${r.key_env_var} (${r.key_configured ? "configured" : "not configured"})` : "none"],
      ["Refresh frequency", r.refresh_frequency], ["Coverage", r.coverage], ["Dataset size", r.dataset_size], ["Known limitations", r.limitations], ["Attribution", r.attribution],
      ["Last attempt", fmt.dt(r.last_attempt_at)], ["Last success", fmt.dt(r.last_success_at)], ["Last error", r.last_error], ["Health", `${r.health_status || "not checked"} ${r.health_message || ""} ${r.health_checked_at ? "(" + fmt.dt(r.health_checked_at) + ")" : ""}`]]);
    $("#src-detail").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function jobs(p) {
    jpage = p || 1;
    const res = await F.guard($("#jobs"), () => F.getPage(`/api/v1/data/jobs?page=${jpage}&per_page=20`));
    if (!res) return;
    F.table($("#jobs"), [{ key: "id", label: "#", num: true }, { key: "source", label: "Source" }, { key: "job_type", label: "Job" }, { key: "target", label: "Target" },
      { key: "status", label: "Status", render: (r) => F.status(r.status) }, { key: "rows_read", label: "Read", num: true, fmt: fmt.int }, { key: "rows_inserted", label: "Inserted", num: true, fmt: fmt.int },
      { key: "rows_duplicate", label: "Dup./unchanged", num: true, fmt: fmt.int }, { key: "rows_invalid", label: "Invalid", num: true, fmt: fmt.int },
      { key: "started_at", label: "Started", fmt: fmt.dt }, { key: "message", label: "Message" }], res.data, { onRow: jobDetail, empty: "No ingestion jobs yet." });
    F.pager($("#jobs"), res.meta, jobs);
  }

  function qualityView(rep) {
    if (!rep) return el("div", { class: "small-note", text: "No quality report recorded." });
    const pairs = Object.entries(rep).filter(([, v]) => typeof v !== "object" || v === null).map(([k, v]) => [k.replace(/_/g, " "), typeof v === "number" ? fmt.int(v) : String(v)]);
    const box = el("div"); F.kv(box, pairs);
    Object.entries(rep).filter(([, v]) => v && typeof v === "object").forEach(([k, v]) => box.appendChild(el("div", { class: "mt-2" }, el("div", { class: "small-note", text: k.replace(/_/g, " ") }), el("pre", { class: "mono", style: "white-space:pre-wrap", text: JSON.stringify(v, null, 2) }))));
    return box;
  }

  function jobDetail(j) {
    F.mount($("#job-detail"), el("section", { class: "cardf detail-panel" }, el("div", { class: "cardf-h" }, el("h2", { text: `Job #${j.id} - ${j.job_type} - ${j.target || ""}` }), F.status(j.status)),
      el("div", { class: "cardf-b" }, el("p", { text: j.message || "" }), qualityView(j.quality_report))));
  }

  function upload(formSel, url, build, out) {
    $(formSel).addEventListener("submit", async (e) => {
      e.preventDefault(); const btn = $(formSel + " button[type=submit]");
      await F.busy(btn, async () => { const r = await F.api("POST", url, build()); F.mount($(out), el("div", { class: r.status === "failed" ? "notice danger" : "notice" }, el("strong", { text: `${r.status}: ` }), r.message), qualityView(r.quality_report)); registry(); jobs(1); });
    });
  }

  F.ready(() => {
    const host = $("#refresh-btns");
    ACTIONS.forEach(([kind, label]) => host.appendChild(el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: label, disabled: !F.can("data:ingest"),
      title: F.can("data:ingest") ? "" : "Requires data:ingest", onclick: (e) => F.busy(e.currentTarget, async () => {
        if (kind === "creditcard" && !confirm("Download the 151 MB OpenML/ULB credit-card fraud dataset (284,807 transactions) and ingest it? This takes several minutes.")) return;
        $("#refresh-status").textContent = `${label}: running...`;
        const r = await F.task("/api/v1/data/refresh/" + kind, {}, (t) => { $("#refresh-status").textContent = `${label}: running (${t.elapsed_seconds || 0}s)`; });
        const items = Array.isArray(r) ? r : [r];
        $("#refresh-status").textContent = `${label}: ` + items.map((x) => `${x.symbol || x.source_key || x.source || ""} ${x.status}${x.message ? " - " + x.message : ""}`).join(" | ");
        F.toast(label + " finished", "ok"); registry(); jobs(1); }) })));
    upload("#up-tx", "/api/v1/data/upload/transactions", () => { const f = new FormData(); f.append("file", $("#up-tx-file").files[0]); if ($("#up-tx-fmt").value) f.append("format", $("#up-tx-fmt").value); return f; }, "#up-tx-res");
    upload("#up-px", "/api/v1/data/upload/prices", () => { const f = new FormData(); f.append("file", $("#up-px-file").files[0]); f.append("symbol", $("#up-px-sym").value); f.append("name", $("#up-px-name").value); f.append("asset_class", $("#up-px-ac").value); return f; }, "#up-px-res");
    if (!F.can("data:ingest")) F.$$("#up-tx button, #up-px button").forEach((b) => { b.disabled = true; b.title = "Requires data:ingest"; });
    registry(); jobs(1);
  });
})();
