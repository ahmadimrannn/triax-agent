const apiBaseInput = document.getElementById("api-base");
const tenantInput = document.getElementById("tenant-id");
const ticketTextInput = document.getElementById("ticket-text");
const form = document.getElementById("ticket-form");
const submitBtn = document.getElementById("submit-btn");
const refreshBtn = document.getElementById("refresh-btn");
const statusBanner = document.getElementById("status-banner");
const ticketList = document.getElementById("ticket-list");
const ticketDetail = document.getElementById("ticket-detail");

function apiBase() {
  return apiBaseInput.value.replace(/\/+$/, "");
}

function showBanner(msg) {
  statusBanner.textContent = msg;
  statusBanner.classList.remove("hidden");
}

async function loadTickets(selectId = null) {
  const resp = await fetch(`${apiBase()}/tickets?limit=15`);
  const data = await resp.json();
  ticketList.innerHTML = "";

  for (const t of data.tickets || []) {
    const li = document.createElement("li");
    if (selectId && t.id === selectId) li.classList.add("active");
    li.innerHTML = `
      <div><span class="badge">${t.source || "api"}</span> <span class="badge">${t.category || "-"}</span></div>
      <div style="margin-top:6px;font-size:0.85rem;">${(t.body || "").slice(0, 72)}...</div>
    `;
    li.onclick = () => inspectTicket(t.id);
    ticketList.appendChild(li);
  }
}

async function inspectTicket(ticketId) {
  const resp = await fetch(`${apiBase()}/tickets/${ticketId}`);
  const data = await resp.json();
  const t = data.ticket;
  const issues = data.issues || [];
  const proposals = data.proposals || [];
  const outbound = data.outbound_log || [];
  const tokens = data.token_usage || [];
  const totalTokens = tokens.reduce((acc, r) => acc + (r.total_tokens || 0), 0);

  const isPending = proposals.some((p) => p.status === "drafted");

  ticketDetail.innerHTML = `
    <h3>Ticket <code>${t.id}</code></h3>
    <p><span class="badge">${t.source || "api"}</span> <span class="badge">${t.urgency}</span> <span class="badge">${t.category}</span></p>
    <h4>1. Triage Issues (${issues.length})</h4>
    <ul>${issues.map((i) => `<li><strong>[${i.category}/${i.urgency}]</strong> ${i.summary}</li>`).join("")}</ul>
    <h4>2. Drafts & Confidence Gate</h4>
    ${proposals.map((p) => `
      <div style="margin-bottom:12px;">
        <span class="badge ${p.status}">${p.status}</span>
        <span class="badge">${p.grounding_status || "n/a"}</span>
        ${p.decided_by ? `<span class="muted">decided by ${p.decided_by}</span>` : ""}
        <pre>${p.draft_text || "(empty draft)"}</pre>
      </div>
    `).join("")}
    ${isPending ? `
      <div style="margin:12px 0;">
        <button class="approve" onclick="decide('${t.id}', 'approve')">Approve & Send</button>
        <button class="reject" onclick="decide('${t.id}', 'reject')">Reject</button>
      </div>
    ` : ""}
    <h4>3. Outbound Log (${outbound.length})</h4>
    <pre>${outbound.length ? JSON.stringify(outbound, null, 2) : "No outbound messages sent."}</pre>
    <h4>4. Token Usage (Total: ${totalTokens})</h4>
    <pre>${tokens.length ? JSON.stringify(tokens, null, 2) : "No token usage recorded."}</pre>
  `;
}

window.decide = async (ticketId, action) => {
  showBanner(`Submitting ${action}...`);
  const resp = await fetch(`${apiBase()}/tickets/${ticketId}/decide`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, reviewer: "demo_ui" }),
  });
  const data = await resp.json();
  if (!resp.ok) {
    showBanner(`Error: ${data.detail || resp.status}`);
    return;
  }
  showBanner(`Decision '${action}' applied (${data.status}).`);
  await inspectTicket(ticketId);
};

form.onsubmit = async (e) => {
  e.preventDefault();
  submitBtn.disabled = true;
  showBanner("Running triage → retrieval → draft → confidence gate...");
  try {
    const resp = await fetch(`${apiBase()}/tickets/process`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tenant_id: tenantInput.value.trim(),
        ticket_text: ticketTextInput.value.trim(),
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      showBanner(`Error: ${data.detail || resp.status}`);
      return;
    }
    const route = data.gate_decision?.route || "unknown";
    showBanner(`Completed! Gate route: ${route} | ticket_id: ${data.ticket_id}`);
    await loadTickets(data.ticket_id);
    if (data.ticket_id) await inspectTicket(data.ticket_id);
  } finally {
    submitBtn.disabled = false;
  }
};

refreshBtn.onclick = () => loadTickets();
loadTickets();
