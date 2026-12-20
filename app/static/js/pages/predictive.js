/* Predictive Intelligence: training, model registry, model cards, predictions, drift and live monitoring. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let cat = null;

  function taskSpec() { return cat.tasks.find((t) => t.key === $("#t-task").value); }
  function onTask() {
    const t = taskSpec();
    F.options($("#t-alg"), t.algorithms, "key", (a) => a.label + (a.available ? "" : " (requires scikit-learn)"));
    F.$$("#t-alg option").forEach((o, i) => { o.disabled = !t.algorithms[i].available; });
    const firstOk = t.algorithms.find((a) => a.available); if (firstOk) $("#t-alg").value = firstOk.key;
    $("#t-sym-wrap").classList.toggle("hidden", t.subject !== "symbol");
    $("#t-ds-wrap").classList.toggle("hidden", !(t.subject === "dataset" && t.key !== "credit_pd"));
    const needsH = ["return_forecast", "volatility_forecast", "trend_classification"].includes(t.key);
    $("#t-h-wrap").classList.toggle("hidden", !needsH);
    $("#t-h").value = { return_forecast: 5, volatility_forecast: 10, trend_classification: 21 }[t.key] || 5;
  }

  async function registry(openId) {
    const rows = await F.guard($("#registry"), () => F.get("/api/v1/ml/models"));
    if (!rows) return;
    F.table($("#registry"), [{ key: "id", label: "#", num: true }, { key: "task_label", label: "Task" }, { key: "subject", label: "Subject" },
      { key: "algorithm", label: "Algorithm" }, { key: "backend", label: "Backend", render: (r) => F.badge(r.backend, r.backend === "scikit-learn" ? "b-info" : "b-neutral") },
      { key: "version", label: "Ver.", num: true }, { key: "headline_metrics", label: "Held-out metrics", sort: false, render: (r) => Object.entries(r.headline_metrics).slice(0, 4).map(([k, v]) => `${k} ${fmt.num(v, 3)}`).join(" | ") || "\u2014" },
      { key: "status", label: "Status", render: (r) => F.status(r.status) }, { key: "created_at", label: "Created", fmt: fmt.dt }],
    rows, { onRow: (r) => detail(r.id), empty: "No models yet - train one above.", scroll: true });
    if (openId) detail(openId);
  }

  async function detail(id) {
    const m = await F.get("/api/v1/ml/models/" + id);
    $("#detail").classList.remove("hidden");
    $("#d-title").textContent = `${m.task_label} - ${m.subject} - ${m.algorithm} v${m.version}`;
    const acts = F.clear($("#d-actions"));
    const priceModel = ["return_forecast", "trend_classification", "volatility_forecast"].includes(m.task);
    if (priceModel && m.algorithm !== "ewma" && F.can("ml:train")) acts.appendChild(el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: "Predict on latest data", onclick: (e) => F.busy(e.currentTarget, async () => { const p = await F.post(`/api/v1/ml/models/${id}/predict`); F.toast(`Prediction stored (data as of ${fmt.date(p.as_of)})`, "ok"); detail(id); }) }));
    if (priceModel) acts.appendChild(el("button", { class: "btn btn-sm btn-outline-secondary", type: "button", text: "Check drift", onclick: (e) => F.busy(e.currentTarget, () => drift(id)) }));
    if (F.can("ml:train")) acts.appendChild(el("button", { class: "btn btn-sm btn-outline-secondary", type: "button", text: m.status === "active" ? "Archive" : "Activate", onclick: async () => { await F.api("PATCH", "/api/v1/ml/models/" + id, { status: m.status === "active" ? "archived" : "active" }); registry(id); } }));
    acts.appendChild(F.exportButtons("model", () => ({ model_id: id })));
    const ex = m.extra || {};
    F.kv($("#d-card"), [["Target", m.target], ["Algorithm / backend", `${m.algorithm} / ${m.backend}`], ["Horizon", m.horizon_days ? m.horizon_days + " trading days" : "\u2014"],
      ["Training period", m.train_period.filter(Boolean).join(" to ") || "\u2014"], ["Test period", m.test_period.filter(Boolean).join(" to ") || "\u2014"],
      ["Rows (train / test)", `${fmt.int(m.n_train)} / ${fmt.int(m.n_test)}`], ["Features", (m.features || []).join(", ")], ["Training time", fmt.num(m.training_seconds, 2) + " s"],
      ["Libraries", Object.entries(m.library_versions || {}).map(([k, v]) => `${k} ${v}`).join(", ")], ["Data provenance", JSON.stringify(m.data_provenance || {})],
      ["Decision threshold", ex.threshold != null ? fmt.num(ex.threshold, 4) + " (chosen on validation data)" : "\u2014"], ["Status", F.status(m.status)], ["Created", fmt.dt(m.created_at)]]);
    $("#d-card").appendChild(el("div", { class: "notice warn mt-2", text: "Limitations: " + (m.limitations || "") }));
    const met = m.metrics || {}, base = m.baseline_metrics || {};
    const scalar = (o) => Object.fromEntries(Object.entries(o || {}).filter(([, v]) => typeof v === "number"));
    const cols = [{ key: "k", label: "Metric", sort: false }, { key: "model", label: "Model", num: true, sort: false }].concat(Object.keys(base).filter((b) => typeof base[b] === "object").map((b) => ({ key: b, label: b.replace(/_/g, " "), num: true, sort: false })));
    const keys = Object.keys(scalar(met));
    F.table($("#dm"), cols, keys.map((k) => { const r = { k, model: fmt.num(met[k], 4) }; Object.keys(base).forEach((b) => { if (typeof base[b] === "object") r[b] = base[b][k] != null ? fmt.num(base[b][k], 4) : ""; }); return r; }), { empty: "No scalar metrics." });
    if (met.confusion) $("#dm").appendChild(el("div", { class: "small-note mt-2", text: `Confusion matrix at threshold ${fmt.num(met.threshold, 3)}: TP ${met.confusion.tp}, FP ${met.confusion.fp}, FN ${met.confusion.fn}, TN ${met.confusion.tn}` + (met.precision_at_k ? ` - precision@${met.precision_at_k.k} = ${fmt.num(met.precision_at_k.value, 3)}` : "") }));
    const imp = (m.feature_importance || []).slice(0, 15);
    if (imp.length) { F.barChart(F.canvas("dimp", ""), imp.map((f) => f.feature), [{ label: "Importance", data: imp.map((f) => f.importance) }], { horizontal: true, tip: (v) => fmt.num(v, 5) }); F.tableToggle($("#dimp-tbl"), F.canvas("dimp", ""), (v) => fmt.num(v, 5)); }
    else F.empty($("#dimp"), "Not applicable for this model type.");
    const wf = m.walk_forward || [];
    if (wf.length) { const ks = Object.keys(wf[0]).filter((k) => !["test", "train_end"].includes(k)); F.table($("#dwf"), [{ key: "test", label: "Test window", sort: false, fmt: (v) => (v || []).join(" to ") }].concat(ks.map((k) => ({ key: k, label: k, num: true, fmt: (v) => fmt.num(v, 4) }))), wf); }
    else F.empty($("#dwf"), "Walk-forward validation applies to time-series tasks.");
    if (met.curves && met.curves.roc && met.curves.roc.length) {
      F.scatterChart(F.canvas("dx", ""), [{ label: "ROC curve", line: true, color: F.SERIES[0], data: met.curves.roc.map(([x, y]) => ({ x, y })) },
        { label: "Precision-recall", line: true, color: F.SERIES[1], data: (met.curves.pr || []).map(([x, y]) => ({ x, y })) },
        { label: "No-skill ROC", line: true, color: "#9aa4b2", dash: [4, 4], data: [{ x: 0, y: 0 }, { x: 1, y: 1 }] }], { xLabel: "FPR (ROC) / recall (PR)", yLabel: "TPR (ROC) / precision (PR)", tipX: (v) => fmt.num(v, 3), tipY: (v) => fmt.num(v, 3) });
      F.tableToggle($("#dx-tbl"), F.canvas("dx", ""), (v) => fmt.num(v, 3)); $("#dx-title").textContent = "ROC and precision-recall curves (test set)";
    } else if (ex.regimes) {
      F.barChart(F.canvas("dx", ""), ex.regimes.map((r) => r.regime), [{ label: "Days", data: ex.regimes.map((r) => r.days) }], { tip: fmt.int });
      $("#dx-title").textContent = "Regimes - current: " + ex.current_regime.regime + " (" + fmt.date(ex.current_regime.date) + ")";
      $("#dx").appendChild(el("div", { class: "small-note mt-2", text: ex.regimes.map((r) => `${r.regime}: avg ann. return ${fmt.pct(r.avg_annualised_return, 1)}, avg vol ${fmt.pct(r.avg_volatility, 1)}`).join(" | ") }));
    } else if (ex.assets) {
      $("#dx-title").textContent = "Asset risk classes"; F.table($("#dx"), [{ key: "symbol", label: "Asset" }, { key: "risk_class", label: "Class" }, { key: "volatility_1y", label: "Vol 1y", num: true, fmt: fmt.pct },
        { key: "max_drawdown_1y", label: "Max DD 1y", num: true, fmt: fmt.pct }, { key: "beta", label: "Beta", num: true, fmt: (v) => fmt.num(v, 2) }], ex.assets);
      $("#dx").appendChild(el("div", { class: "small-note mt-2", text: ex.method }));
    } else if (met.calibration) {
      $("#dx-title").textContent = "Calibration (test set quintiles)"; F.table($("#dx"), [{ key: "bucket", label: "Bucket", num: true }, { key: "count", label: "Loans", num: true },
        { key: "mean_predicted_pd", label: "Mean predicted PD", num: true, fmt: fmt.pct }, { key: "observed_default_rate", label: "Observed default rate", num: true, fmt: fmt.pct }], met.calibration);
    } else F.empty($("#dx"), "No additional diagnostics for this model.");
    F.table($("#dpred"), [{ key: "as_of", label: "Data as of", fmt: fmt.date }, { key: "target_date", label: "Target", fmt: fmt.date },
      { key: "predicted_value", label: "Prediction", num: true, render: (p) => p.predicted_label ? `${p.predicted_label} (p=${fmt.num(p.probability, 2)})` : fmt.num(p.predicted_value, 4) },
      { key: "lower", label: "Interval", num: true, render: (p) => p.lower != null ? `${fmt.num(p.lower, 4)} to ${fmt.num(p.upper, 4)}` : "\u2014" },
      { key: "realized_value", label: "Realised", num: true, render: (p) => p.realized_value != null ? fmt.num(p.realized_value, 4) + (p.realized_label ? " (" + p.realized_label + ")" : "") : "pending" }], m.predictions, { empty: "No stored predictions for this model." });
    F.empty($("#ddrift"), priceModel ? "Click 'Check drift' to compare recent feature distributions with the training window." : "Drift monitoring applies to price-based models.");
    $("#detail").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function drift(id) {
    const d = await F.get(`/api/v1/ml/models/${id}/drift`);
    F.table($("#ddrift"), [{ key: "feature", label: "Feature" }, { key: "psi", label: "PSI", num: true, fmt: (v) => fmt.num(v, 3) },
      { key: "status", label: "Reading", render: (r) => F.badge(r.status || "n/a", r.status === "stable" ? "b-good" : r.status === "moderate shift" ? "b-warning" : r.status ? "b-serious" : "b-neutral") }], d.features);
    $("#ddrift").appendChild(el("div", { class: "small-note mt-2", text: `Reference ${d.reference_period.join(" to ")}; recent ${(d.recent_period || []).map(fmt.date).join(" to ")}. ${d.rule_of_thumb}.` }));
  }

  async function monitor() {
    await F.guard($("#monitor"), async () => {
      const r = await F.post("/api/v1/ml/monitoring/refresh");
      F.table($("#monitor"), [{ key: "name", label: "Model" }, { key: "version", label: "Ver.", num: true }, { key: "realized", label: "Matured", num: true },
        { key: "pending", label: "Pending", num: true }, { key: "live_mae", label: "Live MAE", num: true, fmt: (v) => fmt.num(v, 5) }, { key: "live_hit_rate", label: "Live hit rate", num: true, fmt: (v) => fmt.pct(v, 1) }], r.models, { empty: "No active models." });
      $("#monitor").appendChild(el("div", { class: "small-note mt-2", text: `${r.updated} prediction(s) newly matched to realised outcomes. Live statistics accumulate as stored predictions mature.` }));
      return true;
    });
  }

  async function init() {
    cat = await F.get("/api/v1/ml/catalog");
    const sk = cat.scikit_learn;
    F.mount($("#sk-status"), el("div", { class: sk.available ? "notice" : "notice warn" }, sk.available ? `scikit-learn ${sk.version} (NumPy ${sk.numpy}) is available: Random Forest, Gradient Boosting and Isolation Forest are enabled.`
      : "scikit-learn is not available on this machine (" + sk.error + "). Pure-Python linear/logistic regression, k-means and robust z-score models remain available."));
    F.options($("#t-task"), cat.tasks, "key", (t) => t.label);
    F.options($("#t-sym"), cat.symbols, null, null, "VTI");
    F.options($("#t-ds"), cat.datasets.length ? cat.datasets : [{ key: "synthetic_aml", rows: 0 }], "key", (d) => `${d.key} (${fmt.int(d.rows)} rows)`);
    $("#t-task").addEventListener("change", onTask); onTask();
    if (!F.can("ml:train")) { $("#t-run").disabled = true; $("#t-run").title = "Requires ml:train"; }
    $("#train-form").addEventListener("submit", (e) => { e.preventDefault(); F.busy($("#t-run"), async () => {
      const t = taskSpec(), body = { task: t.key, algorithm: $("#t-alg").value };
      if (t.subject === "symbol") body.symbol = $("#t-sym").value;
      if (t.subject === "dataset" && t.key !== "credit_pd") body.dataset = $("#t-ds").value;
      if (!$("#t-h-wrap").classList.contains("hidden")) body.horizon = Number($("#t-h").value);
      $("#train-status").textContent = "Training started...";
      const m = await F.task("/api/v1/ml/train", body, (s) => { $("#train-status").textContent = `Training... ${s.elapsed_seconds || 0}s elapsed`; });
      $("#train-status").textContent = `Trained ${m.name} v${m.version} in ${fmt.num(m.training_seconds, 1)}s.`;
      registry(m.id); monitor(); }); });
    registry(F.qs("model")); monitor();
  }
  F.ready(init);
})();
