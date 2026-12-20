/* Investigation Cases: queue, case file (notes, linked records, decision) and the append-only audit trail. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let meta = null, page = 1;

  async function stats() {
    meta = await F.get("/api/v1/cases/stats");
    const bs = meta.by_status || {};
    const t = (l, v, m) => el("div", { class: "tile" }, el("div", { class: "tile-label", text: l }), el("div", { class: "tile-value", text: v }), el("div", { class: "tile-meta", text: m || "" }));
    F.mount($("#kpis"), [t("Open cases", fmt.int(meta.open), fmt.int(meta.total) + " in total")].concat(meta.statuses.map((s) => t(s.replace(/_/g, " "), fmt.int(bs[s] || 0), ""))));
    if ($("#f-status").options.length <= 1) F.options($("#f-status"), [""].concat(meta.statuses), null, (s) => s ? s.replace(/_/g, " ") : "All statuses");
  }

  async function list(p) {
    page = p || 1;
    const q = new URLSearchParams({ page, per_page: 20 }); if ($("#f-status").value) q.set("status", $("#f-status").value);
    const res = await F.guard($("#cases"), () => F.getPage("/api/v1/cases?" + q));
    if (!res) return;
    F.table($("#cases"), [{ key: "case_ref", label: "Case" }, { key: "title", label: "Title" }, { key: "case_type", label: "Type" }, { key: "priority", label: "Priority", render: (r) => F.priority(r.priority) },
      { key: "status", label: "Status", render: (r) => F.status(r.status) }, { key: "assigned_to", label: "Assignee" }, { key: "updated_at", label: "Updated", fmt: fmt.dt }],
    res.data, { onRow: (r) => open(r.id), empty: "No cases. Open one from an alert, or create one manually." });
    F.pager($("#cases"), res.meta, list);
  }

  async function open(id) {
    const c = await F.get("/api/v1/cases/" + id);
    const can = F.can("cases:write"), closed = c.status === "closed";
    const head = el("div", { class: "cardf-h" }, el("h2", { text: `${c.case_ref} - ${c.title}` }), F.status(c.status), F.priority(c.priority),
      el("div", { class: "actions" }, F.exportButtons("aml_case", () => ({ case_id: id }))));
    const body = el("div", { class: "cardf-b" });
    const card = el("section", { class: "cardf detail-panel" }, head, body);
    F.mount($("#detail"), card);
    const top = el("div", { class: "grid g2" }), info = el("div"), ctl = el("div"); top.append(info, ctl); body.appendChild(top);
    F.kv(info, [["Type", c.case_type], ["Customer", c.customer ? el("a", { href: "/aml?customer=" + c.customer.id, text: `${c.customer.name} (${c.customer.risk_category || "unscored"})` }) : "\u2014"],
      ["Assigned to", c.assigned_to], ["Created", `${fmt.dt(c.created_at)} by ${c.created_by || ""}`], ["Due date", fmt.date(c.due_date)], ["Decision", c.decision_label || "\u2014"],
      ["Rationale", c.decision_rationale], ["Decided", c.decided_at ? `${fmt.dt(c.decided_at)} by ${c.decided_by}` : "\u2014"]]);
    if (can) {
      const st = el("select", { class: "form-select form-select-sm", "aria-label": "Status" }); F.options(st, meta.statuses.filter((s) => s !== "closed" || closed), null, (s) => s.replace(/_/g, " "), c.status);
      const pr = el("select", { class: "form-select form-select-sm", "aria-label": "Priority" }); F.options(pr, meta.priorities, null, null, c.priority);
      const due = el("input", { type: "date", class: "form-control form-control-sm", value: c.due_date || "", "aria-label": "Due date" });
      ctl.append(el("div", { class: "form-grid" }, el("div", {}, el("label", { text: "Status" }), st), el("div", {}, el("label", { text: "Priority" }), pr), el("div", {}, el("label", { text: "Due date" }), due),
        el("div", {}, el("button", { class: "btn btn-sm btn-primary", type: "button", text: "Update", onclick: async () => { try { await F.api("PATCH", "/api/v1/cases/" + id, { status: st.value, priority: pr.value, due_date: due.value || null }); F.toast("Case updated", "ok"); open(id); list(page); stats(); } catch (e) { F.toast(e.message, "err"); } } }),
          el("button", { class: "btn btn-sm btn-outline-secondary ms-1", type: "button", text: "Assign to me", onclick: async () => { const me = await F.get("/api/v1/me"); await F.api("PATCH", "/api/v1/cases/" + id, { assigned_to: me.id }); open(id); list(page); } }))));
    }
    body.appendChild(el("div", { class: "small-note mt-3 mb-1", text: "Summary" })); body.appendChild(el("p", { text: c.summary || "\u2014" }));
    body.appendChild(el("div", { class: "small-note mt-2 mb-1", text: "Linked supporting records" }));
    const links = el("div"); body.appendChild(links);
    F.table(links, [{ key: "object_type", label: "Type" }, { key: "object_id", label: "ID", num: true }, { key: "summary", label: "Summary" }, { key: "status", label: "Status" }, { key: "added_at", label: "Added", fmt: fmt.dt }], c.links, { empty: "No linked records." });
    if (can && !closed) {
      const typ = el("select", { class: "form-select form-select-sm", "aria-label": "Record type" }); F.options(typ, ["transaction", "aml_alert", "fraud_alert", "screening_result", "customer"]);
      const oid = el("input", { type: "number", min: "1", class: "form-control form-control-sm", placeholder: "record ID", "aria-label": "Record ID" });
      body.appendChild(el("div", { class: "d-flex gap-2 mt-2" }, typ, oid, el("button", { class: "btn btn-sm btn-outline-primary", type: "button", text: "Attach record", onclick: async () => { try { await F.post(`/api/v1/cases/${id}/links`, { object_type: typ.value, object_id: Number(oid.value) }); open(id); } catch (e) { F.toast(e.message, "err"); } } })));
    }
    body.appendChild(el("div", { class: "small-note mt-3 mb-1", text: "Investigation notes" }));
    body.appendChild(el("ul", { class: "list-plain" }, c.notes.length ? c.notes.map((n) => el("li", {}, el("div", { class: "small-note", text: `${fmt.dt(n.created_at)} - ${n.author}` }), el("div", { text: n.body }))) : el("li", { class: "muted", text: "No notes yet." })));
    if (can) {
      const ta = el("textarea", { class: "form-control form-control-sm", rows: "2", maxlength: "10000", placeholder: "Add a note (facts, documents requested, reasoning)", "aria-label": "New note" });
      body.appendChild(el("div", { class: "mt-2" }, ta, el("button", { class: "btn btn-sm btn-outline-primary mt-1", type: "button", text: "Add note", onclick: async () => { try { await F.post(`/api/v1/cases/${id}/notes`, { body: ta.value }); open(id); } catch (e) { F.toast(e.message, "err"); } } })));
    }
    if (can && !closed) {
      const dec = el("select", { class: "form-select form-select-sm", "aria-label": "Decision" }); F.options(dec, Object.entries(meta.decisions).map(([k, v]) => ({ k, v })), "k", (d) => d.v);
      const rat = el("textarea", { class: "form-control form-control-sm", rows: "2", maxlength: "5000", placeholder: "Decision rationale (at least 20 characters)", "aria-label": "Decision rationale" });
      body.appendChild(el("div", { class: "notice mt-3" }, el("div", { class: "small-note mb-1", text: "Record the decision and close the case. Regulatory reports are filed outside FinE AI by authorised staff." }), dec, rat,
        el("button", { class: "btn btn-sm btn-primary mt-1", type: "button", text: "Record decision and close", onclick: async () => { try { await F.post(`/api/v1/cases/${id}/decision`, { decision: dec.value, rationale: rat.value }); F.toast("Decision recorded; case closed", "ok"); open(id); list(page); stats(); } catch (e) { F.toast(e.message, "err"); } } })));
    }
    body.appendChild(el("div", { class: "small-note mt-3 mb-1", text: "Audit trail (append-only)" }));
    const ev = el("div", { class: "table-scroll" }); body.appendChild(ev);
    F.table(ev, [{ key: "created_at", label: "Time", fmt: fmt.dt }, { key: "actor", label: "Actor" }, { key: "event_type", label: "Event" }, { key: "from", label: "From" }, { key: "to", label: "To" }], c.events);
  }

  F.ready(async () => {
    await stats();
    $("#f-status").addEventListener("change", () => list(1));
    $("#new-case").addEventListener("click", () => $("#new-box").classList.toggle("hidden"));
    if (!F.can("cases:write")) { $("#new-case").disabled = true; $("#new-case").title = "Requires cases:write"; }
    $("#new-form").addEventListener("submit", async (e) => { e.preventDefault();
      try { const c = await F.post("/api/v1/cases", { title: $("#nc-title").value, case_type: $("#nc-type").value, priority: $("#nc-prio").value, customer_id: $("#nc-cust").value ? Number($("#nc-cust").value) : null, summary: $("#nc-sum").value });
        F.toast(`Case ${c.case_ref} created`, "ok"); $("#new-box").classList.add("hidden"); list(1); stats(); open(c.id); } catch (err) { F.toast(err.message, "err"); } });
    list(1);
    const id = F.qs("case"); if (id) open(Number(id));
  });
})();
