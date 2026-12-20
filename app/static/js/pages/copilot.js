/* AI Copilot: data-grounded chat. All model calls happen on the server; the API key never reaches the browser. */
(function () {
  const F = FINE, { el, $, fmt } = F;
  let conv = null, ready = false;
  const SUGGEST = ["What is the current risk of my portfolio?", "Which assets contribute most to portfolio volatility?", "Explain the latest backtest and its assumptions.",
    "Which assets have experienced unusual volatility?", "Summarize the open investigation cases.", "Why was the highest-scoring AML alert raised?",
    "What do the latest macro indicators show?", "Explain how FinE AI computes the Sharpe ratio and what it does not tell me."];

  function renderMessage(m) {
    const log = $("#log");
    const box = el("div", { class: "msg " + (m.role === "user" ? "user" : m.role === "error" ? "error" : "") });
    if (m.role === "assistant") {
      const content = el("div"); content.innerHTML = F.markdown(m.content); // markdown() escapes all input before formatting
      box.appendChild(content);
      if (m.citations && m.citations.length) box.appendChild(el("div", { class: "sources" }, el("span", { class: "small-note", text: "Sources:" }),
        m.citations.map((c) => el("a", { class: "b b-info", href: c.page || "#", text: `${c.source}${c.as_of ? " - as of " + fmt.date(c.as_of) : ""}`, title: "Tool: " + c.tool }))));
      if (m.tool_calls && m.tool_calls.length) box.appendChild(el("details", { class: "mt-2" }, el("summary", { class: "small-note", text: `${m.tool_calls.length} data tool call(s)` }),
        el("ul", { class: "small-note" }, m.tool_calls.map((t) => el("li", { text: `${t.name}(${JSON.stringify(t.input)}) - ${t.ok ? "ok" : "error: " + t.error}${t.as_of ? " - as of " + t.as_of : ""} - ${t.ms} ms` })))));
      const u = m.usage || {};
      box.appendChild(el("div", { class: "meta", text: `${m.model || ""} - ${fmt.int(u.input_tokens)} input / ${fmt.int(u.output_tokens)} output tokens${u.cache_read_input_tokens ? " (" + fmt.int(u.cache_read_input_tokens) + " cached)" : ""} - ${fmt.num((m.latency_ms || 0) / 1000, 1)} s` }));
    } else box.appendChild(el("div", { text: m.content }));
    log.appendChild(box); log.scrollTop = log.scrollHeight;
  }

  async function conversations(selectId) {
    const rows = await F.get("/api/v1/copilot/conversations");
    const host = F.clear($("#convs"));
    if (!rows.length) return F.empty(host, "No conversations yet.");
    host.appendChild(el("ul", { class: "list-plain", style: "padding:0 12px" }, rows.map((c) => el("li", {},
      el("a", { href: "#", text: c.title, onclick: (e) => { e.preventDefault(); openConv(c.id); } }),
      el("div", { class: "small-note d-flex justify-content-between" }, fmt.dt(c.updated_at),
        el("a", { href: "#", class: "text-danger", text: "delete", onclick: async (e) => { e.preventDefault(); if (!confirm("Delete this conversation?")) return; await F.api("DELETE", "/api/v1/copilot/conversations/" + c.id); if (conv === c.id) newConv(); conversations(); } }))))));
    if (selectId) openConv(selectId);
  }

  async function openConv(id) {
    const c = await F.get("/api/v1/copilot/conversations/" + id);
    conv = c.id; F.clear($("#log")); c.messages.forEach(renderMessage);
  }

  function newConv() {
    conv = null;
    F.mount($("#log"), el("div", { class: "msg" }, el("strong", { text: "FinE AI Copilot" }),
      el("p", { class: "mt-1", text: "I answer using FinE AI's own data through read-only tools (markets, portfolios, risk, backtests, models, fraud/AML alerts, cases, data sources and methodology documents). Every figure cites its source and date. I cannot place trades or change records, and my answers are research support - not investment, legal or compliance advice." })));
  }

  async function send(text) {
    if (!ready || !text.trim()) return;
    renderMessage({ role: "user", content: text });
    const pending = el("div", { class: "msg" }, el("span", { class: "spinner-border spinner-border-sm" }), " Retrieving data and composing an answer...");
    $("#log").appendChild(pending);
    $("#send").disabled = true; $("#msg").value = "";
    try {
      const r = await F.post("/api/v1/copilot/chat", { message: text, conversation_id: conv });
      pending.remove(); conv = r.conversation_id;
      renderMessage({ role: "assistant", content: r.answer, citations: r.citations, tool_calls: r.tool_calls, usage: r.usage, model: r.model, latency_ms: r.latency_ms });
      conversations();
    } catch (e) { pending.remove(); renderMessage({ role: "error", content: e.message }); }
    finally { $("#send").disabled = !ready; }
  }

  F.ready(async () => {
    const s = await F.get("/api/v1/copilot/status");
    ready = s.configured && s.sdk.available;
    F.mount($("#status"), ready ? el("div", { class: "notice" }, `Connected to the Anthropic API - model ${s.model}, effort ${s.effort}${s.fallbacks !== "off" ? ", server-side refusal fallback " + s.fallbacks : ""}. ${s.tools.length} read-only data tools; the key stays on the server.`)
      : el("div", { class: "notice warn" }, el("strong", { text: "AI Copilot is not configured. " }), s.setup_instructions || ("Anthropic SDK unavailable: " + (s.sdk.error || ""))));
    $("#send").disabled = !ready; $("#msg").disabled = !ready;
    SUGGEST.forEach((q) => $("#suggest").appendChild(el("button", { class: "btn btn-sm btn-outline-secondary", type: "button", text: q, disabled: !ready, onclick: () => send(q) })));
    $("#chat-form").addEventListener("submit", (e) => { e.preventDefault(); send($("#msg").value); });
    $("#msg").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send($("#msg").value); } });
    $("#new-conv").addEventListener("click", newConv);
    newConv(); conversations();
  });
})();
