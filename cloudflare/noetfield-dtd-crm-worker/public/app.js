(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = { deals: [], selected: null };

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[character]));
  }

  function money(minor, currency = "cad") {
    return new Intl.NumberFormat("en-CA", {
      style: "currency", currency: String(currency || "cad").toUpperCase(), maximumFractionDigits: 0
    }).format((Number(minor) || 0) / 100);
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: { accept: "application/json", ...(options.headers || {}) },
      credentials: "same-origin",
      cache: "no-store"
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = result.error || ("HTTP " + response.status);
      throw new Error(message);
    }
    return result;
  }

  function renderKpis(metrics = {}) {
    const items = [
      ["Accepted inquiries", metrics.inquiries ?? 0, "Website intake records"],
      ["Native CRM deals", metrics.deals ?? 0, "Canonical opportunities"],
      ["Internal notices accepted", metrics.internal_notifications_provider_accepted ?? 0, "Provider accepted, not inbox read"],
      ["Stage callbacks delivered", metrics.stage_callbacks_delivered ?? 0, "CRM → DTD verified"]
    ];
    $("#kpis").innerHTML = items.map(([label, value, note]) =>
      '<article class="kpi"><span>' + escapeHtml(label) + '</span><strong>' + escapeHtml(value) +
      '</strong><small>' + escapeHtml(note) + '</small></article>'
    ).join("");
  }

  function renderSimpleList(selector, rows, labelField, countField) {
    const node = $(selector);
    node.innerHTML = rows.length ? rows.map((row) =>
      '<div class="simple-row"><span>' + escapeHtml(String(row[labelField] || "").replaceAll("_", " ")) +
      '</span><strong>' + escapeHtml(row[countField] ?? 0) + '</strong></div>'
    ).join("") : '<p class="empty">No records in this reporting window.</p>';
  }

  function renderStages(rows = []) {
    $("#stages").innerHTML = rows.length ? rows.map((row) =>
      '<div class="stage-card"><span>' + escapeHtml(String(row.stage || "").replaceAll("_", " ")) +
      '</span><strong>' + escapeHtml(row.deals ?? 0) + '</strong><small>' +
      escapeHtml(money(row.estimated_pipeline_minor, row.currency)) + ' estimated</small></div>'
    ).join("") : '<p class="empty">No opportunities in this reporting window.</p>';
  }

  function renderHealth(selector, rows, key) {
    $(selector).innerHTML = rows.length ? rows.map((row) => {
      const status = row[key] || "unknown";
      return '<div class="simple-row"><span>' + escapeHtml(status.replaceAll("_", " ")) +
        '</span><strong class="' + (status === "failed" ? "state-failed" : "state-ok") +
        '">' + escapeHtml(row.events ?? 0) + '</strong></div>';
    }).join("") : '<p class="empty">No integration events.</p>';
  }

  function renderDeals(deals = []) {
    state.deals = deals;
    $("#deal-count").textContent = deals.length + " deals";
    $("#deals").innerHTML = deals.length ? deals.map((deal) => {
      const integration = [];
      if (deal.notification_status) integration.push("notice: " + deal.notification_status);
      if (deal.callback_status) integration.push("sync: " + deal.callback_status);
      return '<tr data-deal-id="' + escapeHtml(deal.id) + '" aria-selected="' +
        (state.selected?.id === deal.id ? "true" : "false") + '">' +
        '<td>' + escapeHtml(deal.account_name) + '</td>' +
        '<td>' + escapeHtml(String(deal.offer || "").replaceAll("_", " ")) + '</td>' +
        '<td><span class="stage-pill">' + escapeHtml(deal.stage) + '</span></td>' +
        '<td>' + escapeHtml(money(deal.estimated_minor, deal.currency)) + '</td>' +
        '<td>' + escapeHtml(deal.owner) + '</td>' +
        '<td>' + escapeHtml(integration.join(" · ") || "—") + '</td></tr>';
    }).join("") : '<tr><td colspan="6" class="empty">No DEMAND TO DEAL opportunities have been recorded yet.</td></tr>';
    $("#deals").querySelectorAll("[data-deal-id]").forEach((row) => {
      row.addEventListener("click", () => selectDeal(row.dataset.dealId));
    });
  }

  function selectDeal(id) {
    const deal = state.deals.find((item) => item.id === id);
    if (!deal) return;
    state.selected = deal;
    $("#deal-id").value = deal.id;
    $("#revision").value = deal.revision;
    $("#deal-company").value = deal.account_name || "";
    $("#deal-offer").value = deal.offer || "";
    $("#deal-stage").value = deal.stage || "NEW";
    $("#deal-owner").value = deal.owner || "";
    $("#deal-next-action").value = deal.next_action || "";
    $("#deal-next-date").value = deal.next_date || "";
    $("#deal-value").value = ((Number(deal.estimated_minor) || 0) / 100).toFixed(2);
    $("#deal-scope").value = deal.accepted_scope_url || "";
    $("#deal-summary").value = deal.summary || "";
    $("#retry-stage").disabled = !deal.lead_id || deal.callback_status === "delivered";
    $("#retry-notice").disabled = !deal.lead_id || deal.notification_status === "provider_accepted";
    renderDeals(state.deals);
    $("#form-status").textContent = "Selected " + deal.account_name + " · revision " + deal.revision;
  }

  async function refreshSummary() {
    const days = Number($("#window").value || 90);
    const data = await api("/api/summary?days=" + encodeURIComponent(days));
    renderKpis(data.metrics || {});
    renderStages(data.by_stage || []);
    renderSimpleList("#offers", data.by_offer || [], "offer", "deals");
    renderHealth("#notifications", data.notification_states || [], "notification_status");
    renderHealth("#callbacks", data.callback_states || [], "callback_status");
    const quality = data.data_quality || {};
    $("#quality").textContent = "Updated " + new Date(data.generated_at).toLocaleString() +
      " · " + quality.revenue_claims +
      " · estimated values remain unverified until a human records evidence in the native CRM.";
  }

  async function refreshDeals() {
    const deals = await api("/api/deals?limit=100");
    renderDeals(deals);
    if (state.selected) {
      const refreshed = deals.find((deal) => deal.id === state.selected.id);
      if (refreshed) selectDeal(refreshed.id);
      else {
        state.selected = null;
        $("#deal-form").reset();
        $("#deal-id").value = "";
        $("#revision").value = "";
      }
    }
  }

  async function refreshAll() {
    $("#form-status").textContent = "Refreshing secure CRM data…";
    try {
      const [health] = await Promise.all([api("/health")]);
      $("#identity").textContent = "SECURE SESSION";
      await Promise.all([refreshSummary(), refreshDeals()]);
      $("#form-status").textContent = "Supabase Postgres connected · native CRM ready";
    } catch (error) {
      $("#identity").textContent = "ACCESS / DATABASE CHECK FAILED";
      $("#form-status").textContent = error.message;
    }
  }

  $("#refresh").addEventListener("click", refreshAll);
  $("#window").addEventListener("change", () => refreshSummary());

  $("#deal-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.selected) {
      $("#form-status").textContent = "Select a deal first.";
      return;
    }
    const amount = Number($("#deal-value").value);
    if (!Number.isFinite(amount) || amount < 0 || amount > 10_000_000_000) {
      $("#form-status").textContent = "Enter a valid non-negative CAD estimate.";
      return;
    }
    const data = {
      expected_revision: Number($("#revision").value),
      stage: $("#deal-stage").value,
      owner: $("#deal-owner").value.trim(),
      next_action: $("#deal-next-action").value.trim(),
      next_date: $("#deal-next-date").value || null,
      estimated_minor: Math.round(amount * 100),
      accepted_scope_url: $("#deal-scope").value.trim(),
      summary: $("#deal-summary").value.trim()
    };
    $("#form-status").textContent = "Saving canonical CRM update…";
    try {
      const result = await api("/api/deals/" + encodeURIComponent(state.selected.id) + "/stage", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(data)
      });
      $("#form-status").textContent = result.callback?.status === "failed"
        ? "CRM saved. DTD callback failed; use Retry DTD stage sync."
        : "CRM update saved. Callback: " + (result.callback?.status || "not linked");
      await Promise.all([refreshSummary(), refreshDeals()]);
    } catch (error) {
      $("#form-status").textContent = error.message;
    }
  });

  $("#retry-stage").addEventListener("click", async () => {
    if (!state.selected) return;
    $("#form-status").textContent = "Retrying signed DTD stage callback…";
    try {
      const result = await api("/api/deals/" + encodeURIComponent(state.selected.id) + "/sync-stage", {
        method: "POST", headers: { "content-type": "application/json" }, body: "{}"
      });
      $("#form-status").textContent = "Stage callback: " + (result.callback?.status || result.status || "complete");
      await Promise.all([refreshSummary(), refreshDeals()]);
    } catch (error) {
      $("#form-status").textContent = error.message;
    }
  });

  $("#retry-notice").addEventListener("click", async () => {
    if (!state.selected?.lead_id) return;
    $("#form-status").textContent = "Retrying internal operations notification…";
    try {
      const result = await api("/api/notifications/" + encodeURIComponent(state.selected.lead_id) + "/retry", {
        method: "POST", headers: { "content-type": "application/json" }, body: "{}"
      });
      $("#form-status").textContent = "Internal notification: " + (result.notification?.status || "unknown");
      await refreshDeals();
    } catch (error) {
      $("#form-status").textContent = error.message;
    }
  });

  refreshAll();
})();
