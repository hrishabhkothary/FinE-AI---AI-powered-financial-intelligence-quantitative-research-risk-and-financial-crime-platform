/* Fraud Detection: runs, explainable alerts, human review and settings. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  const STATUSES = ["new", "in_review", "escalated", "closed_confirmed", "closed_false_positive", "closed_inconclusive"];
  const PRIO_COLOR = { critical: F.STATUS.critical, high: F.STATUS.serious, medium: F.STATUS.warning, low: "#9aa4b2" };
  let page = 1;

  async function stats() {
    const s = await F.get("/api/v1/fraud/stats");
    const ob = s.open_by_priority || {}, lr = s.last_run, ev = lr && lr.stats && lr.stats.evaluation;
    const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value", text: v }), el("div", { class: "tile-meta", text: m || "" }));
    F.mount($("#kpis"), [t("Open alerts", fmt.int(s.open), fmt.int(s.total) + " in total"), t("Critical", fmt.int(ob.critical || 0), "score >= critical band"),
      t("High", fmt.int(ob.high || 0), ""), t("Medium", fmt.int(ob.medium || 0), ""),
      t("Last run precision", ev ? fmt.pct(ev.precision, 1) : "\u2014", ev ? "vs " + ev.label_note.split(";")[0] : "needs labelled data"),
      t("Last run recall", ev ? fmt.pct(ev.recall, 1) : "\u2014", ev ? `${ev.true_positives} of ${ev.labelled_frauds} labelled frauds` : "")]);
    const order = ["critical", "high", "medium", "low"];
    F.barChart(F.canvas("prio", "sm"), order, [{ label: "Open alerts", data: order.map((k) => ob[k] || 0), colors: order.map((k) => PRIO_COLOR[k]) }], { tip: fmt.int });
    F.tableToggle($("#prio-tbl"), F.canvas("prio", "sm"), fmt.int);
    F.options($("#run-ds"), s.datasets.length ? s.datasets : [{ key: "synthetic_aml", rows: 0 }], "key", (d) => `${d.key} (${fmt.int(d.rows)} rows${d.labelled ? ", " + fmt.int(d.labelled) + " labelled" : ""})`, $("#run-ds").value || "synthetic_aml");
    if (lr) {
      const st = lr.stats || {};
      F.mount($("#lastrun"), el("div", { class: "small-note" }, `Last run #${lr.id} on ${lr.dataset} finished ${fmt.dt(lr.finished_at)}: ${fmt.int(st.transactions_scored)} scored, ${fmt.int(st.alerts_created)} new / ${fmt.int(st.alerts_updated)} updated alerts in ${st.seconds}s. Anomaly: ${st.anomaly_method}. Model: ${st.supervised_model}.`,
        ev ? el("div", { class: "notice synth mt-2", text: `Evaluation vs ${ev.label_note}: precision ${fmt.pct(ev.precision, 1)}, recall ${fmt.pct(ev.recall, 1)}, PR-AUC of scores ${fmt.num(ev.pr_auc_of_scores, 3)}.` }) : null));
    }
  }

  async function alerts(p) {
    page = p || 1;
    const q = new URLSearchParams({ page, per_page: 25 });
    if ($("#f-status").value) q.set("status", $("#f-status").value);
    if ($("#f-prio").value) q.set("priority", $("#f-prio").value);
    const res = await F.guard($("#alerts"), () => F.getPage("/api/v1/fraud/alerts?" + q));
    if (!res) return;
    F.table($("#alerts"), [{ key: "id", label: "#", num: true }, { key: "external_id", label: "Transaction" }, { key: "timestamp", label: "Time", fmt: fmt.dt },
      { key: "amount", label: "Amount", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "score", label: "Score", num: true, fmt: (v) => fmt.num(v, 1) },
      { key: "priority", label: "Priority", render: (r) => F.priority(r.priority) }, { key: "indicators", label: "Indicators", sort: false, render: (r) => r.indicators.join(", ") || "anomaly / model" },
      { key: "detection_methods", label: "Methods", sort: false, render: (r) => (r.detection_methods || []).join(" + ") }, { key: "status", label: "Status", render: (r) => F.status(r.status) },
      { key: "is_synthetic", label: "Data", render: (r) => r.is_synthetic ? F.nature("synthetic") : F.nature("genuine_public") }],
    res.data, { onRow: (r) => detail(r.id), empty: "No alerts match the filters. Run detection above." });
    F.pager($("#alerts"), res.meta, alerts);
  }

  async function detail(id) {
    const a = await F.get("/api/v1/fraud/alerts/" + id);
    $("#detail").classList.remove("hidden");
    $("#d-title").textContent = `Fraud alert #${a.id} - transaction ${a.external_id}`;
    const body = F.clear($("#d-body")), tx = a.transaction || {};
    body.appendChild(el("div", { class: "notice danger", text: a.disclaimer }));
    const grid = el("div", { class: "grid g2" }), left = el("div"), right = el("div"); grid.append(left, right); body.appendChild(grid);
    F.kv(left, [["Score", fmt.num(a.score, 1) + " / 100"], ["Priority", F.priority(a.priority)], ["Status", F.status(a.status)], ["Rule points", fmt.num(a.rule_points, 0)],
      ["Anomaly percentile", fmt.pct(a.anomaly_percentile, 1)], ["Model probability", a.model_probability != null ? fmt.num(a.model_probability, 3) : "no supervised model applied"],
      ["Timestamp", fmt.dt(a.timestamp)], ["Amount", fmt.num(a.amount, 2) + " " + (a.currency || "")], ["Channel", a.channel], ["Merchant category", tx.merchant_category],
      ["Origin country", tx.origin_country], ["Counterparty", tx.counterparty_name], ["Account", tx.account], ["Dataset", a.dataset],
      ["Ground-truth label", tx.label == null ? "none" : tx.label ? `1 (${tx.typology || "fraud"})` : "0"], ["Customer", a.customer ? el("a", { href: "/aml?customer=" + a.customer.id, text: `${a.customer.name} (${a.customer.country})` }) : "\u2014"]]);
    right.appendChild(el("div", { class: "small-note mb-1", text: "Why this was flagged" }));
    const ind = el("div"); right.appendChild(ind);
    F.table(ind, [{ key: "code", label: "Indicator" }, { key: "label", label: "Meaning" }, { key: "detail", label: "Evidence" }, { key: "points", label: "Points", num: true }], a.indicators_detail || [], { empty: "No rule fired; score driven by anomaly / model components." });
    right.appendChild(el("p", { class: "small-note mt-2", text: a.explanation }));
    if (a.account_history.length) { body.appendChild(el("div", { class: "small-note mt-3 mb-1", text: "Recent account history (up to the alerted transaction)" })); const h = el("div"); body.appendChild(h);
      F.table(h, [{ key: "timestamp", label: "Time", fmt: fmt.dt }, { key: "amount", label: "Amount", num: true, fmt: (v) => fmt.num(v, 2) }, { key: "channel", label: "Channel" }, { key: "merchant_category", label: "MCC" }, { key: "origin_country", label: "Country" }], a.account_history); }
    if (a.review_note) body.appendChild(el("pre", { class: "mono small-note mt-2", text: a.review_note }));
    const acts = F.clear($("#d-actions"));
    if (F.can("fraud:write")) {
      const sel = el("select", { class: "form-select form-select-sm", style: "width:auto", "aria-label": "New status" }); F.options(sel, STATUSES, null, (s) => s.replace(/_/g, " "), a.status);
      const note = el("input", { class: "form-control form-control-sm", style: "width:240px", placeholder: "review note", "aria-label": "Review note", maxlength: "2000" });
      acts.append(sel, note, el("button", { class: "btn btn-sm btn-primary", type: "button", text: "Save", onclick: async () => { await F.api("PATCH", "/api/v1/fraud/alerts/" + id, { status: sel.value, note: note.value }); F.toast("Alert updated", "ok"); detail(id); alerts(page); stats(); } }));
    }
    if (F.can("cases:write")) acts.appendChild(el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: "Open case", onclick: async () => { const c = await F.post("/api/v1/cases/from-alert", { alert_type: "fraud_alert", alert_id: id }); F.toast(`Case ${c.case_ref} opened`, "ok"); location.href = "/cases?case=" + c.id; } }));
    $("#detail").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function config() {
    const c = await F.get("/api/v1/fraud/config");
    const box = F.clear($("#cfg-fields"));
    Object.entries(c).forEach(([k, v]) => box.appendChild(el("div", {}, el("label", { for: "cfg-" + k, text: k.replace(/_/g, " ") }),
      el("input", { id: "cfg-" + k, class: "form-control form-control-sm", value: Array.isArray(v) ? v.join(",") : v, "data-kind": Array.isArray(v) ? "list" : typeof v }))));
    if (!F.can("fraud:write")) F.$$("#cfg-form input, #cfg-form button").forEach((x) => { x.disabled = true; });
  }

  F.ready(() => {
    F.options($("#f-status"), [""].concat(STATUSES), null, (s) => s ? s.replace(/_/g, " ") : "All statuses");
    ["#f-status", "#f-prio"].forEach((s) => $(s).addEventListener("change", () => alerts(1)));
    F.mount($("#f-export"), F.exportButtons("fraud_alerts", () => ({ status: $("#f-status").value || undefined, priority: $("#f-prio").value || undefined })));
    if (!F.can("fraud:write")) { $("#run-btn").disabled = true; $("#run-btn").title = "Requires fraud:write"; }
    $("#run-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#run-btn"), async () => {
      const r = await F.task("/api/v1/fraud/run", { dataset: $("#run-ds").value, use_model: $("#run-model").checked, days: $("#run-days").value || null });
      F.toast(`Scored ${fmt.int(r.transactions_scored)} transactions: ${r.alerts_created} new alerts`, "ok"); stats(); alerts(1); }); });
    $("#cfg-form").addEventListener("submit", async (e) => { e.preventDefault(); const body = {};
      F.$$("#cfg-fields input").forEach((i) => { const k = i.id.slice(4); body[k] = i.dataset.kind === "list" ? i.value.split(",").map((x) => x.trim()).filter(Boolean) : i.dataset.kind === "number" ? Number(i.value) : i.value; });
      try { await F.api("PUT", "/api/v1/fraud/config", body); F.toast("Settings saved - they apply to the next detection run", "ok"); } catch (err) { F.toast(err.message, "err"); } });
    stats(); alerts(1); config();
  });
})();
