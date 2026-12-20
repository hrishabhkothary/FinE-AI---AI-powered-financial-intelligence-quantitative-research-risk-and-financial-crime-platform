/* AML Monitoring: alerts, entity risk profiles, sanctions screening and rule configuration. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  const STATUSES = ["new", "in_review", "escalated", "closed_suspicious", "closed_not_suspicious", "closed_false_positive"];
  let apage = 1, cpage = 1, spage = 1;

  async function stats() {
    const s = await F.get("/api/v1/aml/stats");
    const ev = s.last_run && s.last_run.stats && s.last_run.stats.evaluation, cr = s.customers_by_risk || {};
    const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value", text: v }), el("div", { class: "tile-meta", text: m || "" }));
    F.mount($("#kpis"), [t("Open AML alerts", fmt.int(s.open), fmt.int(s.total) + " in total"), t("High / critical open", fmt.int((s.open_by_priority.high || 0) + (s.open_by_priority.critical || 0)), ""),
      t("High-risk customers", fmt.int((cr.high || 0) + (cr.very_high || 0)), "of " + fmt.int(Object.values(cr).reduce((a, b) => a + b, 0)) + " scored"),
      t("Typology recall", ev ? fmt.pct(ev.transaction_recall, 1) : "\u2014", ev ? "labelled synthetic typologies" : "needs labelled data"),
      t("Alert precision", ev ? fmt.pct(ev.alert_precision, 1) : "\u2014", ev ? "alerts containing a labelled typology" : "")]);
    const br = s.by_rule || {}, keys = Object.keys(br).sort();
    if (keys.length) { F.barChart(F.canvas("rules", "sm"), keys, [{ label: "Alerts", data: keys.map((k) => br[k]) }], { tip: fmt.int }); F.tableToggle($("#rules-tbl"), F.canvas("rules", "sm"), fmt.int); }
    else F.empty($("#rules"), "No alerts yet - run monitoring.");
    F.options($("#f-rule"), [{ code: "", name: "All rules" }].concat(s.rules), "code", (r) => r.code ? `${r.code} ${r.name}` : r.name, $("#f-rule").value);
    F.options($("#run-ds"), s.datasets.length ? s.datasets : [{ key: "synthetic_aml", rows: 0 }], "key", (d) => `${d.key} (${fmt.int(d.rows)} rows)`, "synthetic_aml");
    if (s.last_run) {
      const st = s.last_run.stats || {};
      F.mount($("#lastrun"), el("div", { class: "small-note" }, `Last run #${s.last_run.id} finished ${fmt.dt(s.last_run.finished_at)}: ${fmt.int(st.transactions_monitored)} transactions, ${st.alerts_created} new alerts, ${st.customers_rescored} customers re-scored (${st.seconds}s).`,
        ev ? el("div", { class: "notice synth mt-2" }, ev.note, el("div", { class: "mt-1", text: Object.entries(ev.by_typology).map(([k, v]) => `${k}: ${v.detected}/${v.labelled}`).join(" | ") })) : null));
    }
  }

  async function alerts(p) {
    apage = p || 1;
    const q = new URLSearchParams({ page: apage, per_page: 25 });
    if ($("#f-status").value) q.set("status", $("#f-status").value);
    if ($("#f-rule").value) q.set("rule", $("#f-rule").value);
    const res = await F.guard($("#alerts"), () => F.getPage("/api/v1/aml/alerts?" + q));
    if (!res) return;
    F.table($("#alerts"), [{ key: "id", label: "#", num: true }, { key: "rule_code", label: "Rule" }, { key: "rule_name", label: "Typology" }, { key: "customer_name", label: "Customer" },
      { key: "account", label: "Account" }, { key: "total_amount", label: "Amount", num: true, fmt: (v) => fmt.num(v, 0) }, { key: "transaction_count", label: "Txns", num: true },
      { key: "score", label: "Score", num: true, fmt: (v) => fmt.num(v, 0) }, { key: "priority", label: "Priority", render: (r) => F.priority(r.priority) },
      { key: "status", label: "Status", render: (r) => F.status(r.status) }, { key: "window_end", label: "Window end", fmt: fmt.date }, { key: "is_synthetic", label: "Data", render: (r) => r.is_synthetic ? F.nature("synthetic") : "" }],
    res.data, { onRow: (r) => detail(r.id), empty: "No AML alerts. Run monitoring above." });
    F.pager($("#alerts"), res.meta, alerts);
  }

  async function detail(id) {
    const a = await F.get("/api/v1/aml/alerts/" + id);
    $("#detail").classList.remove("hidden");
    $("#d-title").textContent = `${a.rule_code} - ${a.rule_name} (alert #${a.id})`;
    const b = F.clear($("#d-body"));
    b.appendChild(el("div", { class: "notice danger", text: a.disclaimer }));
    const k = el("div"); b.appendChild(k);
    F.kv(k, [["Explanation", a.explanation], ["Customer", a.customer_id ? el("a", { href: "#", text: a.customer_name, onclick: (e) => { e.preventDefault(); bootstrap.Tab.getOrCreateInstance($("#tab-cust")).show(); profile(a.customer_id); } }) : "\u2014"],
      ["Account", a.account], ["Window", `${fmt.dt(a.window_start)} to ${fmt.dt(a.window_end)}`], ["Total amount", fmt.num(a.total_amount, 2)], ["Score / priority", el("span", {}, fmt.num(a.score, 0) + " ", F.priority(a.priority))],
      ["Status", F.status(a.status)], ["Evidence", JSON.stringify(a.evidence)], ["Reviewer", a.reviewed_by]]);
    const tx = el("div", { class: "mt-3" }); b.appendChild(tx);
    F.table(tx, [{ key: "timestamp", label: "Time", fmt: fmt.dt }, { key: "external_id", label: "Transaction" }, { key: "amount", label: "Amount", num: true, fmt: (v) => fmt.num(v, 2) },
      { key: "channel", label: "Channel" }, { key: "from", label: "From" }, { key: "to", label: "To" }, { key: "counterparty", label: "Counterparty" }, { key: "counterparty_country", label: "Country" },
      { key: "typology_label", label: "Ground-truth label", render: (r) => r.typology_label ? F.badge(r.typology_label, "b-synthetic") : "" }], a.transactions);
    if (a.review_note) b.appendChild(el("pre", { class: "mono small-note mt-2", text: a.review_note }));
    const acts = F.clear($("#d-actions"));
    if (F.can("aml:write")) {
      const sel = el("select", { class: "form-select form-select-sm", style: "width:auto", "aria-label": "Status" }); F.options(sel, STATUSES, null, (s) => s.replace(/_/g, " "), a.status);
      const note = el("input", { class: "form-control form-control-sm", style: "width:240px", placeholder: "review note", "aria-label": "Review note", maxlength: "2000" });
      acts.append(sel, note, el("button", { class: "btn btn-sm btn-primary", type: "button", text: "Save", onclick: async () => { await F.api("PATCH", "/api/v1/aml/alerts/" + id, { status: sel.value, note: note.value }); F.toast("Alert updated", "ok"); detail(id); alerts(apage); stats(); } }));
    }
    if (F.can("cases:write")) acts.appendChild(el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: "Open case", onclick: async () => { const c = await F.post("/api/v1/cases/from-alert", { alert_type: "aml_alert", alert_id: id }); F.toast(`Case ${c.case_ref} opened`, "ok"); location.href = "/cases?case=" + c.id; } }));
    $("#detail").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function customers(p) {
    cpage = p || 1;
    const q = new URLSearchParams({ page: cpage, per_page: 20 });
    if ($("#c-q").value) q.set("q", $("#c-q").value);
    if ($("#c-cat").value) q.set("category", $("#c-cat").value);
    const res = await F.guard($("#customers"), () => F.getPage("/api/v1/aml/customers?" + q));
    if (!res) return;
    F.table($("#customers"), [{ key: "name", label: "Customer" }, { key: "entity_type", label: "Type" }, { key: "country", label: "Ctry" },
      { key: "risk_score", label: "Risk", num: true, fmt: (v) => fmt.num(v, 0) }, { key: "risk_category", label: "Category", render: (r) => F.badge((r.risk_category || "unscored").replace("_", " "), { very_high: "b-critical", high: "b-serious", medium: "b-warning", low: "b-good" }[r.risk_category] || "b-neutral") },
      { key: "alerts", label: "Alerts", num: true }, { key: "is_synthetic", label: "", render: (r) => r.is_synthetic ? F.nature("synthetic") : "" }], res.data, { onRow: (r) => profile(r.id) });
    F.pager($("#customers"), res.meta, customers);
  }

  async function profile(id) {
    const d = await F.get("/api/v1/aml/customers/" + id), c = d.customer;
    const host = F.clear($("#profile"));
    const card = el("section", { class: "cardf detail-panel" }, el("div", { class: "cardf-h" }, el("h2", { text: c.name }), el("span", { class: "sub", text: `${c.external_ref} - ${c.entity_type} - ${c.country}` }),
      el("div", { class: "actions" }, c.is_synthetic ? F.nature("synthetic") : null,
        F.can("aml:write") ? el("button", { class: "btn btn-sm btn-outline-secondary", type: "button", text: "Screen this customer", onclick: () => { bootstrap.Tab.getOrCreateInstance($("#tab-screen")).show(); $("#scr-name").value = c.name; $("#scr-type").value = c.entity_type === "business" ? "business" : "individual"; screen(null, id); } }) : null)));
    const body = el("div", { class: "cardf-b" }); card.appendChild(body); host.appendChild(card);
    const top = el("div", { class: "grid g2" }), k = el("div"), comp = el("div"); top.append(k, comp); body.appendChild(top);
    F.kv(k, [["Risk score", el("strong", { text: fmt.num(c.risk_score, 1) + " / 100" })], ["Risk category", (c.risk_category || "").replace("_", " ")], ["KYC rating", c.kyc_risk], ["PEP", fmt.bool(c.pep)],
      ["Industry", c.industry], ["Declared monthly volume", fmt.num(c.declared_monthly_volume, 0)], ["Onboarded", fmt.date(c.onboarding_date)], ["Scored", fmt.dt(c.last_scored_at)], ["Source", c.source]]);
    F.table(comp, [{ key: "component", label: "Score component" }, { key: "points", label: "Points", num: true }, { key: "detail", label: "Why" }], c.risk_components || [], { empty: "Not scored yet." });
    const chartBox = el("div", { class: "chart-box sm mt-3" }), cv = el("canvas", { id: "cust-canvas" }); chartBox.appendChild(cv); body.appendChild(el("div", { class: "small-note mt-3", text: "Monthly activity (last 180 days)" })); body.appendChild(chartBox);
    const ma = d.monthly_activity;
    F.barChart(cv, ma.map((m) => m.month), [{ label: "Inflow", data: ma.map((m) => m.inflow) }, { label: "Outflow", data: ma.map((m) => m.outflow) }], { y: "money", tip: (v) => fmt.num(v, 0) });
    const sections = [["Accounts", d.accounts, [{ key: "account_ref", label: "Account" }, { key: "type", label: "Type" }, { key: "country", label: "Ctry" }, { key: "opened", label: "Opened", fmt: fmt.date }]],
      ["Top counterparties", d.top_counterparties, [{ key: "direction", label: "Dir." }, { key: "counterparty", label: "Counterparty" }, { key: "amount", label: "Amount", num: true, fmt: (v) => fmt.num(v, 0) }]],
      ["AML alerts", d.aml_alerts, [{ key: "rule_code", label: "Rule" }, { key: "score", label: "Score", num: true }, { key: "status", label: "Status", render: (r) => F.status(r.status) }, { key: "window_end", label: "When", fmt: fmt.date }]],
      ["Investigation cases", d.cases, [{ key: "case_ref", label: "Case", render: (r) => el("a", { href: "/cases?case=" + r.id, text: r.case_ref }) }, { key: "title", label: "Title" }, { key: "status", label: "Status", render: (r) => F.status(r.status) }]],
      ["Screening history", d.screening, [{ key: "screened_at", label: "When", fmt: fmt.dt }, { key: "status", label: "Outcome", render: (r) => F.status(r.status) }, { key: "disposition", label: "Disposition" }, { key: "top_score", label: "Top score", num: true }]],
      ["Recent transactions", d.recent_transactions, [{ key: "timestamp", label: "Time", fmt: fmt.dt }, { key: "direction", label: "Dir." }, { key: "amount", label: "Amount", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "channel", label: "Channel" }, { key: "counterparty_country", label: "Ctry" }, { key: "typology_label", label: "Label" }]]];
    sections.forEach(([title, rows, cols]) => { body.appendChild(el("div", { class: "small-note mt-3 mb-1", text: title })); const t = el("div", { class: "table-scroll" }); body.appendChild(t); F.table(t, cols, rows, { empty: "None." }); });
  }

  async function screenStatus() {
    const s = await F.get("/api/v1/screening/status");
    $("#scr-thr").value = s.threshold;
    F.mount($("#scr-status"), el("div", { class: s.loaded ? (s.stale ? "notice warn" : "notice") : "notice danger" },
      s.loaded ? `Loaded list: ${s.lists.join(", ")} - ${fmt.int(s.entries)} records - version ${s.version} - loaded ${fmt.dt(s.loaded_at)} (${s.age_days} days ago)${s.stale ? " - STALE: refresh in Data Sources" : ""}.` : "No sanctions list is loaded: screening will return 'source unavailable' (the name is NOT screened). Load the OFAC SDN list in Data Sources.",
      el("div", { class: "small-note mt-1", text: "Not covered: " + s.not_covered.join(", ") + ". A 'no potential match' result is never a clearance." })));
  }

  function renderScreen(r) {
    const cls = { potential_match: "notice warn", no_potential_match: "notice", screening_error: "notice danger", source_unavailable: "notice danger" }[r.status];
    const box = el("section", { class: "cardf detail-panel" }, el("div", { class: "cardf-h" }, el("h2", { text: `Screening: "${r.query_name}"` }), F.status(r.status), r.disposition ? F.status(r.disposition) : null));
    const body = el("div", { class: "cardf-b" }, el("div", { class: cls, text: r.interpretation }),
      el("div", { class: "small-note mb-2", text: `List version: ${r.list_version || "none"} - threshold ${r.threshold} - screened ${fmt.dt(r.screened_at)}` }));
    box.appendChild(body);
    if (r.matches && r.matches.length) { const t = el("div"); body.appendChild(t);
      F.table(t, [{ key: "name", label: "Listed name" }, { key: "matched_name", label: "Matched on (normalised)" }, { key: "score", label: "Similarity", num: true, fmt: (v) => fmt.num(v, 3) },
        { key: "method", label: "Method" }, { key: "entry_type", label: "Type" }, { key: "programs", label: "Programs" }, { key: "uid", label: "OFAC ID" }, { key: "note", label: "Note" }], r.matches); }
    if (r.status === "potential_match" && r.id && F.can("aml:write")) {
      const sel = el("select", { class: "form-select form-select-sm", style: "width:auto", "aria-label": "Disposition" });
      F.options(sel, ["unresolved", "confirmed_match", "reviewed_non_match"], null, (s) => s.replace(/_/g, " "), r.disposition);
      const note = el("input", { class: "form-control form-control-sm", placeholder: "rationale (required, 10+ characters)", maxlength: "2000", "aria-label": "Rationale" });
      body.appendChild(el("div", { class: "d-flex gap-2 mt-2" }, sel, note, el("button", { class: "btn btn-sm btn-primary", type: "button", text: "Record disposition", onclick: async () => {
        try { const u = await F.api("PATCH", "/api/v1/screening/results/" + r.id, { disposition: sel.value, note: note.value }); F.toast("Disposition recorded", "ok"); renderScreen(u); results(spage); } catch (e) { F.toast(e.message, "err"); } } }),
        F.can("cases:write") ? el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: "Open case", onclick: async () => { const c = await F.post("/api/v1/cases/from-alert", { alert_type: "screening_result", alert_id: r.id }); location.href = "/cases?case=" + c.id; } }) : null));
      if (r.disposition_note) body.appendChild(el("div", { class: "small-note mt-1", text: `Rationale (${r.disposition_by || ""}): ${r.disposition_note}` }));
    }
    F.mount($("#scr-result"), box);
  }

  async function screen(e, customerId) {
    if (e) e.preventDefault();
    try { const r = await F.post("/api/v1/screening/screen", { name: $("#scr-name").value, entity_type: $("#scr-type").value || null, threshold: $("#scr-thr").value ? Number($("#scr-thr").value) : null, customer_id: customerId || null }); renderScreen(r); results(1); }
    catch (err) { F.toast(err.message, "err"); }
  }

  async function results(p) {
    spage = p || 1;
    const res = await F.guard($("#scr-results"), () => F.getPage(`/api/v1/screening/results?page=${spage}&per_page=15`));
    if (!res) return;
    F.table($("#scr-results"), [{ key: "screened_at", label: "When", fmt: fmt.dt }, { key: "query_name", label: "Name" }, { key: "customer_name", label: "Customer" },
      { key: "status", label: "Outcome", render: (r) => F.status(r.status) }, { key: "disposition", label: "Disposition", render: (r) => r.disposition ? F.status(r.disposition) : "" },
      { key: "top_score", label: "Top score", num: true, fmt: (v) => fmt.num(v, 3) }, { key: "screened_by", label: "By" }], res.data, { onRow: renderScreen, empty: "No screenings yet." });
    F.pager($("#scr-results"), res.meta, results);
  }

  async function watch(p) {
    const q = $("#watch-q") ? $("#watch-q").value : "";
    const res = await F.guard($("#watch"), () => F.getPage(`/api/v1/screening/watchlist?per_page=15&page=${p || 1}&q=${encodeURIComponent(q)}`));
    if (!res) return;
    F.table($("#watch"), [{ key: "uid", label: "ID" }, { key: "name", label: "Name" }, { key: "type", label: "Type" }, { key: "programs", label: "Programs" },
      { key: "aliases", label: "Aliases", sort: false, render: (r) => (r.aliases || []).slice(0, 3).join("; ") }], res.data, { empty: "No entries (load the OFAC list in Data Sources)." });
    F.pager($("#watch"), res.meta, watch);
  }

  async function rules() {
    const cfg = await F.get("/api/v1/aml/config");
    const box = F.clear($("#rules-fields"));
    Object.entries(cfg).forEach(([rule, params]) => {
      const fs = el("fieldset", { class: "mb-3" }, el("legend", { class: "small-note", style: "font-weight:650", text: rule.replace(/_/g, " ") }));
      const grid = el("div", { class: "form-grid" }); fs.appendChild(grid);
      Object.entries(params).forEach(([k, v]) => {
        const id = `r-${rule}-${k}`;
        const input = typeof v === "boolean" ? el("select", { id, class: "form-select form-select-sm", "data-kind": "bool" }, el("option", { value: "true", text: "enabled", selected: v }), el("option", { value: "false", text: "disabled", selected: !v }))
          : el("input", { id, class: "form-control form-control-sm", value: Array.isArray(v) ? v.join(",") : v, "data-kind": Array.isArray(v) ? "list" : "number" });
        input.dataset.rule = rule; input.dataset.key = k;
        grid.appendChild(el("div", {}, el("label", { for: id, text: k.replace(/_/g, " ") }), input));
      });
      box.appendChild(fs);
    });
    if (!F.can("aml:write")) F.$$("#rules-form input, #rules-form select, #rules-form button").forEach((x) => { x.disabled = true; });
  }

  F.ready(() => {
    F.options($("#f-status"), [""].concat(STATUSES), null, (s) => s ? s.replace(/_/g, " ") : "All statuses");
    ["#f-status", "#f-rule"].forEach((s) => $(s).addEventListener("change", () => alerts(1)));
    if (!F.can("aml:write")) { ["#run-btn", "#scr-batch", "#c-rescore"].forEach((s) => { $(s).disabled = true; $(s).title = "Requires aml:write"; }); }
    $("#run-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#run-btn"), async () => { const r = await F.task("/api/v1/aml/run", { dataset: $("#run-ds").value }); F.toast(`${fmt.int(r.transactions_monitored)} transactions monitored: ${r.alerts_created} new alerts`, "ok"); stats(); alerts(1); }); });
    $("#c-q").addEventListener("change", () => customers(1)); $("#c-cat").addEventListener("change", () => customers(1));
    $("#c-rescore").addEventListener("click", (e) => F.busy(e.currentTarget, async () => { const r = await F.post("/api/v1/aml/rescore"); F.toast(`${r.rescored} customers re-scored`, "ok"); customers(cpage); }));
    $("#scr-form").addEventListener("submit", screen);
    $("#scr-batch").addEventListener("click", (e) => F.busy(e.currentTarget, async () => { const r = await F.task("/api/v1/screening/batch"); F.toast(`${r.screened} customers screened: ${JSON.stringify(r.outcomes)}`, "ok"); results(1); }));
    $("#tab-cust").addEventListener("shown.bs.tab", () => customers(cpage));
    $("#tab-screen").addEventListener("shown.bs.tab", () => { screenStatus(); results(1);
      if (!$("#watch-q")) { const q = el("input", { id: "watch-q", class: "form-control form-control-sm", style: "width:200px", placeholder: "search name or program", "aria-label": "Search watchlist" }); q.addEventListener("change", () => watch(1)); $("#watch-actions").prepend(q); }
      watch(1); });
    $("#tab-rules").addEventListener("shown.bs.tab", rules);
    $("#rules-form").addEventListener("submit", async (e) => { e.preventDefault(); const body = {};
      F.$$("#rules-fields [data-rule]").forEach((i) => { body[i.dataset.rule] = body[i.dataset.rule] || {}; body[i.dataset.rule][i.dataset.key] = i.dataset.kind === "bool" ? i.value === "true" : i.dataset.kind === "list" ? i.value.split(",").map((x) => x.trim()).filter(Boolean) : Number(i.value); });
      try { await F.api("PUT", "/api/v1/aml/config", body); F.toast("Rule configuration saved - applies to the next monitoring run", "ok"); } catch (err) { F.toast(err.message, "err"); } });
    stats(); alerts(1);
    const cust = F.qs("customer"); if (cust) { bootstrap.Tab.getOrCreateInstance($("#tab-cust")).show(); profile(Number(cust)); }
    const al = F.qs("alert"); if (al) detail(Number(al));
  });
})();
