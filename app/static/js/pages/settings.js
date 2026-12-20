/* Settings & Administration: account, system, integrations, security, role matrix, users and audit log. */
(function () {
  const F = FINE, { el, $, fmt } = F;

  async function users() {
    const rows = await F.guard($("#users"), () => F.get("/api/v1/admin/users"));
    if (!rows) return;
    F.table($("#users"), [{ key: "username", label: "User" }, { key: "full_name", label: "Name" },
      { key: "role", label: "Role", render: (u) => { const s = el("select", { class: "form-select form-select-sm", style: "width:auto", "aria-label": "Role for " + u.username });
        F.options(s, ["admin", "research_analyst", "risk_analyst", "compliance_analyst", "viewer"], null, null, u.role);
        s.addEventListener("change", async () => { try { await F.api("PATCH", "/api/v1/admin/users/" + u.id, { role: s.value }); F.toast("Role updated", "ok"); } catch (e) { F.toast(e.message, "err"); users(); } }); return s; } },
      { key: "active", label: "Active", render: (u) => el("button", { class: "btn btn-sm " + (u.active ? "btn-outline-secondary" : "btn-outline-success"), type: "button", text: u.active ? "Deactivate" : "Activate",
        onclick: async () => { try { await F.api("PATCH", "/api/v1/admin/users/" + u.id, { active: !u.active }); users(); } catch (e) { F.toast(e.message, "err"); } } }) },
      { key: "last_login_at", label: "Last login", fmt: fmt.dt }, { key: "locked", label: "Locked", fmt: fmt.bool },
      { key: "_r", label: "", sort: false, render: (u) => el("button", { class: "btn btn-sm btn-link", type: "button", text: "reset password", onclick: async () => {
        if (!confirm(`Generate a new random password for ${u.username}?`)) return;
        const r = await F.api("PATCH", "/api/v1/admin/users/" + u.id, { reset_password: true });
        F.mount($("#user-msg"), el("div", { class: "notice warn" }, `New password for ${u.username}: `, el("code", { text: r.new_password }), " - shown once; share it securely.")); } }) }], rows);
  }

  async function audit(p) {
    const q = new URLSearchParams({ page: p || 1, per_page: 30 });
    if ($("#a-action").value) q.set("action", $("#a-action").value);
    if ($("#a-outcome").value) q.set("outcome", $("#a-outcome").value);
    const res = await F.guard($("#audit"), () => F.getPage("/api/v1/admin/audit?" + q));
    if (!res) return;
    F.table($("#audit"), [{ key: "timestamp", label: "Time", fmt: fmt.dt }, { key: "username", label: "User" }, { key: "action", label: "Action" },
      { key: "object_type", label: "Object" }, { key: "object_id", label: "ID" }, { key: "outcome", label: "Outcome", render: (r) => F.badge(r.outcome, r.outcome === "success" ? "b-good" : r.outcome === "denied" ? "b-critical" : "b-serious") },
      { key: "ip_address", label: "IP" }, { key: "details", label: "Details (redacted)", sort: false, render: (r) => el("span", { class: "mono", text: JSON.stringify(r.details || {}).slice(0, 160) }) }], res.data);
    F.pager($("#audit"), res.meta, audit);
  }

  F.ready(async () => {
    const [me, sys] = await Promise.all([F.get("/api/v1/me"), F.get("/api/v1/admin/system")]);
    F.kv($("#me"), [["Username", me.username], ["Name", me.full_name], ["Role", me.role], ["Permissions", el("span", {}, me.permissions.map((p) => F.badge(p, "b-info")))]]);
    F.kv($("#sys"), [["Application", `${sys.app.name} ${sys.app.version} (${sys.app.environment}${sys.app.demo_mode ? ", demo mode" : ""})`], ["Python", sys.python], ["Platform", sys.platform],
      ["Database", `${sys.database.engine} - ${sys.database.location}`], ["Machine learning", sys.machine_learning.available ? `scikit-learn ${sys.machine_learning.version}, NumPy ${sys.machine_learning.numpy}` : "pure-Python fallback (" + sys.machine_learning.error + ")"],
      ["Packages", Object.entries(sys.packages).map(([k, v]) => `${k} ${v || "not installed"}`).join(" | ")]]);
    const ig = sys.integrations;
    F.mount($("#integr"), el("div", {}, el("table", { class: "table-fine" }, el("tbody", {}, Object.entries(ig).map(([k, v]) => el("tr", {}, el("td", { text: k }), el("td", {}, typeof v === "boolean" ? F.badge(v ? "configured" : "not configured", v ? "b-good" : "b-neutral") : String(v)))))),
      el("div", { class: "notice mt-3" }, "To add or change a key: open the file ", el("code", { text: ".env" }), " in the FinE AI folder with Notepad, set for example ", el("code", { text: "ANTHROPIC_API_KEY=..." }),
        " or ", el("code", { text: "TIINGO_API_KEY=..." }), ", save, then restart run.bat. Keys are never stored in the database or shown in the browser.")));
    const sc = sys.security;
    F.kv($("#secconf"), [["CSRF protection", fmt.bool(sc.csrf)], ["Rate limiting", fmt.bool(sc.rate_limiting)], ["Secure (HTTPS-only) cookies", fmt.bool(sc.secure_cookies)],
      ["Session lifetime", sc.session_hours + " hours"], ["Max upload size", sc.max_upload_mb + " MB"], ["Password hashing", "scrypt (Werkzeug) with per-password salt"],
      ["Content-Security-Policy", "self-hosted scripts only, no inline scripts"], ["Audit log", "append-only, details redacted"]]);
    const perms = Object.keys(sys.permissions), roles = Object.keys(sys.roles);
    F.table($("#matrix"), [{ key: "perm", label: "Permission", sort: false }, { key: "desc", label: "Meaning", sort: false }].concat(roles.map((r) => ({ key: r, label: r.replace(/_/g, " "), sort: false, render: (row) => row[r] ? "\u2713" : "" }))),
      perms.map((p) => Object.assign({ perm: p, desc: sys.permissions[p] }, Object.fromEntries(roles.map((r) => [r, sys.roles[r].includes(p)])))));
    if ($("#users")) {
      users(); audit(1);
      $("#user-form").addEventListener("submit", async (e) => { e.preventDefault();
        try { const u = await F.post("/api/v1/admin/users", { username: $("#u-name").value, role: $("#u-role").value, full_name: $("#u-full").value });
          F.mount($("#user-msg"), el("div", { class: "notice warn" }, `User ${u.username} created. Initial password: `, el("code", { text: u.initial_password }), " - shown once; share it securely."));
          users(); } catch (err) { F.toast(err.message, "err"); } });
      $("#a-action").addEventListener("change", () => audit(1)); $("#a-outcome").addEventListener("change", () => audit(1));
    }
  });
})();
