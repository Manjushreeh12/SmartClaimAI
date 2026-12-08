const state = {
  token: "",
  apiBase: (
    (window.SMARTCLAIM_CONFIG && window.SMARTCLAIM_CONFIG.API_BASE) ||
    "http://127.0.0.1:8010"
  ).replace(/\/+$/, ""),
  authPortal: "customer",
  authMode: "login",
  user: null,
  customers: [],
  policies: [],
  claims: [],
  metrics: null,
  statusFilter: "ALL",
  engineMode: "ollama",
  selectedClaimId: null,
  activeTab: null,
};

const PAGE_META = {
  "tab-cust-overview": {
    title: "Policyholder Overview",
    subtitle: "View active policies, coverage limits, and start a new claim.",
  },
  "tab-file-claim": {
    title: "File a New Claim",
    subtitle: "Submit incident details, invoices, and damage photos for instant AI triage.",
  },
  "tab-my-claims": {
    title: "My Claims & Tracker",
    subtitle: "Track review stages, upload requested documents, and download notice PDFs.",
  },
  "tab-my-profile": {
    title: "Profile & Claim History",
    subtitle: "Manage your contact details and view lifetime claim totals.",
  },
  "tab-adjuster-queue": {
    title: "Claims Operations Queue",
    subtitle: "Review incoming claims, inspect evidence, and approve payouts.",
  },
  "tab-customers": {
    title: "Customer Directory",
    subtitle: "Saved policyholder records and lifetime payout summaries.",
  },
  "tab-policies": {
    title: "Policy Registry",
    subtitle: "Issue new insurance policies and manage active or expired coverage.",
  },
  "tab-policy-qa": {
    title: "Policy Clause Assistant",
    subtitle: "Ask coverage questions grounded directly in policy wording.",
  },
};

function apiUrl(path) {
  return `${state.apiBase}${path}`;
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function badgeClass(text) {
  const s = String(text || "").toLowerCase();
  if (s.includes("approved") || s.includes("fast-track") || s.includes("active") || s.includes("low")) {
    return "badge-ok";
  }
  if (s.includes("reject") || s.includes("escalat") || s.includes("expired") || s.includes("duplicate") || s.includes("inactive")) {
    return "badge-alert";
  }
  return "badge-warn";
}

function formatMoney(num) {
  if (num === null || num === undefined || num === "") return "Pending";
  return `Rs. ${Number(num).toLocaleString("en-IN")}`;
}

function initials(name) {
  return (name || "U")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");
}

function showToast(msg, isError = false) {
  const el = document.getElementById("global-toast");
  el.textContent = msg;
  el.className = `toast ${isError ? "toast-error" : ""}`;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 4200);
}

function formatErrorDetail(detail, fallback = "Request failed") {
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (d && d.msg ? d.msg : JSON.stringify(d))).join("; ");
  }
  return JSON.stringify(detail);
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  const resp = await fetch(apiUrl(path), { ...options, headers });
  if (resp.status === 401) {
    logout();
    throw new Error("Session expired. Please sign in again.");
  }
  if (!resp.ok) {
    let errMsg = `Request failed (${resp.status})`;
    try {
      const data = await resp.json();
      if (data.detail) errMsg = formatErrorDetail(data.detail, errMsg);
    } catch (_) {}
    throw new Error(errMsg);
  }
  return resp;
}

/* ---------- Auth ---------- */
function setAuthPortal(portal) {
  state.authPortal = portal;
  const isCust = portal === "customer";
  document.getElementById("portal-btn-customer").classList.toggle("active", isCust);
  document.getElementById("portal-btn-adjuster").classList.toggle("active", !isCust);

  document.getElementById("auth-heading").textContent = isCust
    ? "Customer Portal"
    : "Adjuster / Admin Portal";
  document.getElementById("auth-subheading").textContent = isCust
    ? "Sign in or register as a policyholder to file and track claims."
    : "Sign in or register as a claims adjuster to review, settle, and manage policies.";

  document.getElementById("login-submit-btn").textContent = isCust
    ? "Sign In as Customer"
    : "Sign In as Adjuster / Admin";
  document.getElementById("register-submit-btn").textContent = isCust
    ? "Register Customer Account"
    : "Register Adjuster Account";

  document.getElementById("reg-customer-fields").classList.toggle("hidden", !isCust);
  document.getElementById("reg-adjuster-fields").classList.toggle("hidden", isCust);
  document.getElementById("demo-customer-box").classList.toggle("hidden", !isCust);
  document.getElementById("demo-adjuster-box").classList.toggle("hidden", isCust);
  document.getElementById("login-error").classList.add("hidden");
}

function setAuthMode(mode) {
  state.authMode = mode;
  const isLogin = mode === "login";
  document.getElementById("mode-btn-login").classList.toggle("active", isLogin);
  document.getElementById("mode-btn-register").classList.toggle("active", !isLogin);
  document.getElementById("login-form").classList.toggle("hidden", !isLogin);
  document.getElementById("register-form").classList.toggle("hidden", isLogin);
  document.getElementById("login-error").classList.add("hidden");
}

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = document.getElementById("login-username").value.trim();
  const password = document.getElementById("login-password").value;
  await performLogin(username, password, state.authPortal);
});

document.getElementById("register-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");

  try {
    const payload = {
      username: document.getElementById("reg-username").value.trim(),
      password: document.getElementById("reg-password").value,
      role: state.authPortal,
      full_name: document.getElementById("reg-fullname").value.trim(),
      email: document.getElementById("reg-email").value.trim(),
      phone: document.getElementById("reg-phone").value.trim(),
      address: document.getElementById("reg-address").value.trim(),
      starter_category: document.getElementById("reg-starter-cat").value,
      admin_code: document.getElementById("reg-admin-code").value.trim(),
    };
    const resp = await fetch(apiUrl("/api/auth/register"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(formatErrorDetail(data.detail, "Registration failed"));
    }
    state.token = data.token;
    state.user = data.user;
    e.target.reset();
    await enterPortal();
    if (data.starter_policy) {
      showToast(`Welcome ${data.user.full_name}! Starter policy ${data.starter_policy.policy_id} issued.`);
    } else {
      showToast(`Welcome ${data.user.full_name}! Adjuster account created.`);
    }
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
});

async function quickLogin(username, password, portalRole) {
  setAuthPortal(portalRole);
  setAuthMode("login");
  document.getElementById("login-username").value = username;
  document.getElementById("login-password").value = password;
  await performLogin(username, password, portalRole);
}

async function performLogin(username, password, portalRole) {
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");
  try {
    const resp = await fetch(apiUrl("/api/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password, portal_role: portalRole }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(formatErrorDetail(data.detail, "Login failed"));
    }
    state.token = data.token;
    state.user = data.user;
    await enterPortal();
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
}

function logout() {
  state.token = "";
  state.user = null;
  state.selectedClaimId = null;
  localStorage.removeItem("smartclaim_token");
  document.getElementById("app-view").classList.add("hidden");
  document.getElementById("login-view").classList.remove("hidden");
}

async function checkBackendHealth() {
  try {
    const hResp = await fetch(apiUrl("/api/health"));
    const hData = await hResp.json();
    if (hData.ollama_models && hData.ollama_models.length > 0) {
      state.engineMode = "ollama";
    } else if (hData.gemini_enabled) {
      state.engineMode = "gemini";
    } else {
      state.engineMode = "offline";
    }
  } catch (_) {
    state.engineMode = "offline";
  }
}

async function refreshMe() {
  const resp = await apiFetch("/api/auth/me");
  const data = await resp.json();
  state.user = data.user;
  renderProfileView();
  renderCustomerOverview();
}

async function initApp() {
  localStorage.removeItem("smartclaim_token");
  setAuthPortal("customer");
  setAuthMode("login");
  await checkBackendHealth();
}

async function enterPortal() {
  await checkBackendHealth();
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-view").classList.remove("hidden");

  const isAdjuster = state.user.role === "adjuster";
  document.getElementById("role-badge").textContent = isAdjuster ? "Claims Ops" : "Customer";
  document.getElementById("user-greeting").textContent = state.user.full_name;
  document.getElementById("user-avatar").textContent = initials(state.user.full_name);
  document.getElementById("user-role-sub").textContent = isAdjuster ? "Adjuster / Admin" : "Policyholder";

  const tabs = isAdjuster
    ? [
        { id: "tab-adjuster-queue", label: "Claims Queue", icon: "◈" },
        { id: "tab-customers", label: "Customers", icon: "◎" },
        { id: "tab-policies", label: "Policy Registry", icon: "▤" },
        { id: "tab-policy-qa", label: "Policy Q&A", icon: "✦" },
      ]
    : [
        { id: "tab-cust-overview", label: "Overview", icon: "◈" },
        { id: "tab-file-claim", label: "File a Claim", icon: "＋" },
        { id: "tab-my-claims", label: "My Claims", icon: "▤" },
        { id: "tab-my-profile", label: "My Profile", icon: "◎" },
        { id: "tab-policy-qa", label: "Policy Q&A", icon: "✦" },
      ];

  const nav = document.getElementById("nav-tabs");
  nav.innerHTML = tabs
    .map(
      (t) =>
        `<button type="button" class="nav-item" data-tab="${t.id}" onclick="switchTab('${t.id}')">
          <span>${t.icon}</span>
          <span>${esc(t.label)}</span>
        </button>`
    )
    .join("");

  if (isAdjuster) {
    await loadCustomers();
  } else {
    renderProfileView();
  }
  await loadPolicies();
  await loadClaims();
  switchTab(tabs[0].id);
}

function switchTab(tabId) {
  state.activeTab = tabId;
  Object.keys(PAGE_META).forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("hidden", id !== tabId);
  });
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  const meta = PAGE_META[tabId] || { title: "SmartClaim AI", subtitle: "" };
  document.getElementById("page-title").textContent = meta.title;
  document.getElementById("page-subtitle").textContent = meta.subtitle;
}

/* ---------- Customer Overview ---------- */
function renderCustomerOverview() {
  if (!state.user || state.user.role !== "customer") return;
  const activePolicies = state.policies.filter((p) => p.status === "Active").length;
  const openClaims = state.claims.filter(
    (c) => !["Approved", "Rejected"].includes(c.reviewer_status)
  ).length;

  document.getElementById("cust-overview-kpis").innerHTML = `
    <div class="kpi-box"><div class="section-label">Active Policies</div><div class="kpi-val">${activePolicies}</div></div>
    <div class="kpi-box"><div class="section-label">Open Claims</div><div class="kpi-val">${openClaims}</div></div>
    <div class="kpi-box"><div class="section-label">Total Reimbursed</div><div class="kpi-val">${formatMoney(state.user.total_payout_received || 0)}</div></div>
  `;

  const grid = document.getElementById("cust-policy-cards");
  if (!state.policies.length) {
    grid.innerHTML = `<div class="empty-state">No policies assigned to your account yet.</div>`;
    return;
  }
  grid.innerHTML = state.policies
    .map(
      (p) => `
      <div class="card" style="margin-bottom:0;">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem;">
          <code>${esc(p.policy_id)}</code>
          <span class="badge ${badgeClass(p.status)}">${esc(p.status)}</span>
        </div>
        <div style="font-weight:700; margin-top:0.55rem;">${esc(p.plan_name)}</div>
        <div class="muted small">${esc(p.claim_category)} · Valid ${esc(p.valid_from)} to ${esc(p.valid_to)}</div>
        <div style="margin-top:0.7rem; font-size:0.84rem;">
          Limit: <strong>${formatMoney(p.coverage_limit)}</strong> · Deductible: ${formatMoney(p.deductible)}
        </div>
        <div class="btn-row" style="margin-top:0.8rem;">
          <button type="button" class="btn btn-primary btn-sm" onclick="startClaimForPolicy('${esc(p.policy_id)}')">
            File Claim on Policy
          </button>
        </div>
      </div>`
    )
    .join("");
}

function startClaimForPolicy(policyId) {
  switchTab("tab-file-claim");
  document.getElementById("cust-policy-select").value = policyId;
  renderCustomerPolicyPreview();
}

/* ---------- User Profile & Directory ---------- */
function renderProfileView() {
  if (!state.user || state.user.role !== "customer") return;
  document.getElementById("prof-fullname").value = state.user.full_name || "";
  document.getElementById("prof-email").value = state.user.email || "";
  document.getElementById("prof-phone").value = state.user.phone || "";
  document.getElementById("prof-address").value = state.user.address || "";

  document.getElementById("prof-stats-box").innerHTML = `
    <div class="kpi-grid" style="grid-template-columns:1fr 1fr; margin-bottom:0.75rem;">
      <div class="kpi-box"><div class="section-label">Total Claims</div><div class="kpi-val">${state.user.total_claims || 0}</div></div>
      <div class="kpi-box"><div class="section-label">Settled Claims</div><div class="kpi-val">${state.user.settled_claims || 0}</div></div>
      <div class="kpi-box"><div class="section-label">Payout Received</div><div class="kpi-val">${formatMoney(state.user.total_payout_received || 0)}</div></div>
      <div class="kpi-box"><div class="section-label">Last Claim</div><div class="kpi-val" style="font-size:0.92rem;">${esc(state.user.last_claim_at || "None yet")}</div></div>
    </div>
    <div class="muted small">Username: <code>${esc(state.user.username)}</code> · Account created: ${esc(state.user.created_at || "Active")}</div>
  `;
}

document.getElementById("profile-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const payload = {
      full_name: document.getElementById("prof-fullname").value.trim(),
      email: document.getElementById("prof-email").value.trim(),
      phone: document.getElementById("prof-phone").value.trim(),
      address: document.getElementById("prof-address").value.trim(),
    };
    const resp = await apiFetch("/api/users/me", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    state.user = data.user;
    document.getElementById("user-greeting").textContent = state.user.full_name;
    document.getElementById("user-avatar").textContent = initials(state.user.full_name);
    renderProfileView();
    showToast("Saved your profile details.");
  } catch (err) {
    showToast(err.message, true);
  }
});

async function loadCustomers() {
  if (!state.user || state.user.role !== "adjuster") return;
  const resp = await apiFetch("/api/users");
  const data = await resp.json();
  state.customers = data.customers || [];

  const tbody = document.getElementById("customers-tbody");
  if (tbody) {
    tbody.innerHTML = state.customers
      .map(
        (u) => `
        <tr>
          <td><code>${esc(u.username)}</code></td>
          <td><strong>${esc(u.full_name)}</strong></td>
          <td>${esc(u.email)}<br><span class="muted small">${esc(u.phone || "-")}</span></td>
          <td>${esc(u.address || "-")}</td>
          <td>${u.total_claims || 0}</td>
          <td>${u.settled_claims || 0}</td>
          <td><strong>${formatMoney(u.total_payout_received || 0)}</strong></td>
          <td class="muted small">${esc(u.last_claim_at || "Never")}</td>
        </tr>`
      )
      .join("");
  }

  const ownerSel = document.getElementById("new-owner");
  if (ownerSel) {
    ownerSel.innerHTML = state.customers
      .map(
        (u) =>
          `<option value="${esc(u.username)}">${esc(u.username)} (${esc(u.full_name)})</option>`
      )
      .join("");
  }
}

/* ---------- Policies ---------- */
async function loadPolicies() {
  const resp = await apiFetch("/api/policies");
  const data = await resp.json();
  state.policies = data.policies || [];

  const custSel = document.getElementById("cust-policy-select");
  if (custSel) {
    custSel.innerHTML = state.policies
      .map(
        (p) =>
          `<option value="${esc(p.policy_id)}">${esc(p.policy_id)} · ${esc(p.claim_category)} (${esc(p.status)})</option>`
      )
      .join("");
    renderCustomerPolicyPreview();
  }
  renderPoliciesTable();
  renderCustomerOverview();
}

document.getElementById("cust-policy-select").addEventListener("change", renderCustomerPolicyPreview);

function renderCustomerPolicyPreview() {
  const pid = document.getElementById("cust-policy-select").value;
  const p = state.policies.find((x) => x.policy_id === pid);
  const box = document.getElementById("cust-policy-preview");
  if (!p) {
    box.innerHTML = `<span class="muted">No policies assigned to this account.</span>`;
    return;
  }
  box.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem;">
      <strong>${esc(p.plan_name)}</strong>
      <span class="badge ${badgeClass(p.status)}">${esc(p.status)}</span>
    </div>
    <div class="muted small" style="margin-top:0.25rem;">
      Term: ${esc(p.valid_from)} to ${esc(p.valid_to)} · Limit: ${formatMoney(p.coverage_limit)} · Deductible: ${formatMoney(p.deductible)}
    </div>
  `;
}

function renderPoliciesTable() {
  const tbody = document.getElementById("policies-tbody");
  if (!tbody) return;
  tbody.innerHTML = state.policies
    .map((p) => {
      const nextStatus = p.status === "Active" ? "Expired" : "Active";
      return `
      <tr>
        <td><code>${esc(p.policy_id)}</code></td>
        <td>${esc(p.holder_name)}</td>
        <td>${esc(p.claim_category)}</td>
        <td>${formatMoney(p.coverage_limit)} / ${formatMoney(p.deductible)}</td>
        <td>${esc(p.valid_to)}</td>
        <td><span class="badge ${badgeClass(p.status)}">${esc(p.status)}</span></td>
        <td>
          <button type="button" class="btn btn-sm" onclick="togglePolicyStatus('${esc(p.policy_id)}', '${nextStatus}')">
            Set ${nextStatus}
          </button>
        </td>
      </tr>`;
    })
    .join("");
}

async function togglePolicyStatus(policyId, newStatus) {
  try {
    await apiFetch(`/api/policies/${encodeURIComponent(policyId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: newStatus }),
    });
    showToast(`Policy ${policyId} updated to ${newStatus}.`);
    await loadPolicies();
  } catch (err) {
    showToast(err.message, true);
  }
}

document.getElementById("create-policy-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const payload = {
      policy_id: document.getElementById("new-pid").value.trim().toUpperCase(),
      owner_username: document.getElementById("new-owner").value,
      holder_name: document.getElementById("new-holder").value.trim(),
      claim_category: document.getElementById("new-cat").value,
      plan_name: document.getElementById("new-plan").value.trim(),
      valid_from: document.getElementById("new-from").value,
      valid_to: document.getElementById("new-to").value,
      coverage_limit: Number(document.getElementById("new-limit").value),
      deductible: Number(document.getElementById("new-deductible").value),
      status: "Active",
    };
    await apiFetch("/api/policies", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    showToast(`Issued policy ${payload.policy_id}.`);
    e.target.reset();
    await loadPolicies();
  } catch (err) {
    showToast(err.message, true);
  }
});

/* ---------- Customer Claim Filing ---------- */
function fillCustomerSample(kind) {
  const txtEl = document.getElementById("cust-claim-text");
  if (kind === "complete") {
    txtEl.value =
      "My car met with an accident on 28 November 2026. The front bumper and headlights are damaged. The estimated repair cost is Rs. 45000. I have photographs of the accident but have not yet submitted the repair invoice.";
  } else {
    txtEl.value =
      "My car got damaged recently and needs repairs. Please process my insurance claim as soon as possible.";
  }
}

function resetClaimForm() {
  document.getElementById("submit-claim-form").reset();
  renderCustomerPolicyPreview();
  document.getElementById("cust-submit-result").innerHTML = `
    <div class="empty-state">
      <strong>Instant AI Triage Preview</strong>
      <p class="muted">Your completeness score, policy validation, and estimated payout appear here immediately after submission.</p>
    </div>`;
}

document.getElementById("submit-claim-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("submit-claim-btn");
  const originalText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Running AI Triage...";

  try {
    const fd = new FormData();
    fd.append("policy_id", document.getElementById("cust-policy-select").value);
    fd.append("claim_text", document.getElementById("cust-claim-text").value);
    fd.append("engine_mode", state.engineMode);

    const docFile = document.getElementById("cust-doc-file").files[0];
    if (docFile) fd.append("document", docFile);

    const photos = document.getElementById("cust-photos").files;
    for (const ph of photos) {
      fd.append("photos", ph);
    }

    const resp = await apiFetch("/api/claims/submit", { method: "POST", body: fd });
    const data = await resp.json();
    state.selectedClaimId = data.claim.claim_code;
    document.getElementById("cust-submit-result").innerHTML = renderClaimDetailHtml(data.claim, false);
    showToast(`Claim ${data.claim.claim_code} submitted!`);
    await loadClaims();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = originalText;
  }
});

/* ---------- Claims List, Tracker & Adjuster Queue ---------- */
async function loadClaims() {
  const resp = await apiFetch("/api/claims");
  const data = await resp.json();
  state.claims = data.claims || [];
  state.metrics = data.metrics || {};

  if (state.user.role === "adjuster") {
    renderAdjusterDashboard();
    await loadCustomers();
  } else {
    renderCustomerClaimsTable();
    await refreshMe();
  }
}

function renderCustomerClaimsTable() {
  const tbody = document.getElementById("cust-claims-tbody");
  if (!state.claims.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">No claims filed yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = state.claims
    .map(
      (c) => `
      <tr class="clickable ${c.claim_code === state.selectedClaimId ? "selected-row" : ""}" onclick="selectClaim('${esc(c.claim_code)}', false)">
        <td><code>${esc(c.claim_code)}</code></td>
        <td>${esc(c.policy_id)}</td>
        <td>${esc(c.estimated_cost)}</td>
        <td>${c.completeness_score}%</td>
        <td><span class="badge ${badgeClass(c.reviewer_status)}">${esc(c.reviewer_status)}</span></td>
      </tr>`
    )
    .join("");
}

function renderAdjusterDashboard() {
  const m = state.metrics || {};
  document.getElementById("adj-kpis").innerHTML = `
    <div class="kpi-box"><div class="section-label">Total Claims</div><div class="kpi-val">${m.total || 0}</div></div>
    <div class="kpi-box"><div class="section-label">Pending Review</div><div class="kpi-val">${m.pending || 0}</div></div>
    <div class="kpi-box"><div class="section-label">Approved Claims</div><div class="kpi-val">${m.approved || 0}</div></div>
    <div class="kpi-box"><div class="section-label">Approved Payout</div><div class="kpi-val">${formatMoney(m.total_approved_payout || 0)}</div></div>
  `;

  const byCat = m.by_category || {};
  const maxCat = Math.max(1, ...Object.values(byCat));
  const barsEl = document.getElementById("adj-category-bars");
  if (!Object.keys(byCat).length) {
    barsEl.innerHTML = `<span class="muted small">No claims logged yet.</span>`;
  } else {
    barsEl.innerHTML = Object.entries(byCat)
      .map(
        ([cat, count]) => `
        <div class="cat-bar-row">
          <span style="width:130px;">${esc(cat)}</span>
          <div class="cat-bar-track"><div class="cat-bar-fill" style="width:${Math.round((count / maxCat) * 100)}%"></div></div>
          <strong>${count}</strong>
        </div>`
      )
      .join("");
  }

  const statuses = ["ALL", "Pending Review", "Request Documents", "Approved", "Escalated to SIU", "Rejected"];
  document.getElementById("adj-filter-pills").innerHTML = statuses
    .map(
      (st) =>
        `<button type="button" class="pill-btn ${state.statusFilter === st ? "active" : ""}" onclick="setStatusFilter('${st}')">${st === "ALL" ? "All" : st}</button>`
    )
    .join("");

  renderAdjusterTable();
}

function setStatusFilter(st) {
  state.statusFilter = st;
  renderAdjusterDashboard();
}

function renderAdjusterTable() {
  const query = (document.getElementById("adj-search")?.value || "").trim().toLowerCase();
  const rows = state.claims.filter((c) => {
    const matchStatus = state.statusFilter === "ALL" || c.reviewer_status === state.statusFilter;
    const matchQuery =
      !query ||
      c.claim_code.toLowerCase().includes(query) ||
      c.holder_name.toLowerCase().includes(query) ||
      c.policy_id.toLowerCase().includes(query);
    return matchStatus && matchQuery;
  });

  const tbody = document.getElementById("adj-claims-tbody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">No matching claims.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map(
      (c) => `
      <tr class="clickable ${c.claim_code === state.selectedClaimId ? "selected-row" : ""}" onclick="selectClaim('${esc(c.claim_code)}', true)">
        <td><code>${esc(c.claim_code)}</code></td>
        <td>${esc(c.holder_name)}</td>
        <td>${formatMoney(c.net_payout_estimate)}</td>
        <td>${c.completeness_score}%</td>
        <td><span class="badge ${badgeClass(c.reviewer_status)}">${esc(c.reviewer_status)}</span></td>
      </tr>`
    )
    .join("");
}

async function selectClaim(claimCode, isAdjuster) {
  state.selectedClaimId = claimCode;
  if (isAdjuster) renderAdjusterTable();
  else renderCustomerClaimsTable();

  try {
    const resp = await apiFetch(`/api/claims/${encodeURIComponent(claimCode)}`);
    const data = await resp.json();
    const targetId = isAdjuster ? "adj-claim-detail" : "cust-claim-detail";
    document.getElementById(targetId).innerHTML = renderClaimDetailHtml(data.claim, isAdjuster);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderClaimDetailHtml(claim, isAdjuster) {
  const payload = claim.full_payload || {};
  const rules = payload.policy_rules || {};
  const checklist = rules.checklist || [];
  const flags = rules.rule_flags || [];
  const aiRisks = (payload.ai_analysis && payload.ai_analysis.risk_indicators) || [];
  const docs = claim.documents || [];
  const photos = docs.filter((d) => d.file_type === "photo");
  const files = docs.filter((d) => d.file_type === "document");
  const logs = claim.audit_logs || [];
  const custInfo = claim.customer_details || {};

  const isSettled = claim.reviewer_status === "Approved" || claim.reviewer_status === "Rejected";
  const inReview = claim.reviewer_status !== "Pending Review" || claim.completeness_score < 100;

  const pdfUrl = apiUrl(
    `/api/claims/${encodeURIComponent(claim.claim_code)}/settlement-pdf?token=${encodeURIComponent(state.token)}`
  );

  const checklistHtml = checklist
    .map((item) => `<div>${item.present ? "✅" : "❌"} ${esc(item.item)}</div>`)
    .join("");

  function classifyRiskLabel(text) {
    const low = String(text || "").toLowerCase();
    if (low.includes("duplicate")) return "Duplicate Check";
    if (low.includes("expired") || low.includes("inactive") || low.includes("policy term") || low.includes("coverage inactive")) {
      return "Policy Validity";
    }
    if (low.includes("exceeds") || low.includes("limit") || low.includes("threshold") || low.includes("amount")) {
      return "Coverage & Payout";
    }
    if (low.includes("invoice") || low.includes("bill") || low.includes("photo") || low.includes("document") || low.includes("receipt") || low.includes("missing") || low.includes("summary")) {
      return "Missing Document";
    }
    if (low.includes("date") || low.includes("yesterday") || low.includes("recently")) {
      return "Date Verification";
    }
    return "Verification Note";
  }

  const combinedFindings = [];
  const seenFindings = new Set();
  for (const item of [...flags, ...aiRisks]) {
    const normalized = String(item || "").trim();
    if (!normalized) continue;
    const key = normalized.toLowerCase();
    if (seenFindings.has(key)) continue;
    seenFindings.add(key);
    combinedFindings.push(`<li><strong>${classifyRiskLabel(normalized)}:</strong> ${esc(normalized)}</li>`);
  }
  const findingsHtml = combinedFindings.join("");

  const photosHtml = photos.length
    ? `<div class="section-label" style="margin-top:0.85rem;">Uploaded Evidence Photos</div>
       <div class="photo-grid">${photos.map((p) => `<a href="${esc(apiUrl(p.file_path))}" target="_blank"><img src="${esc(apiUrl(p.file_path))}" alt="${esc(p.file_name)}" /></a>`).join("")}</div>`
    : "";

  const filesHtml = files.length
    ? `<div style="margin-top:0.6rem;"><strong>Documents:</strong> ${files
        .map((f) => `<a href="${esc(apiUrl(f.file_path))}" target="_blank">${esc(f.file_name)}</a>`)
        .join(", ")}</div>`
    : "";

  const timelineHtml = logs
    .map(
      (l) => `
      <div class="timeline-item">
        <div><strong>${esc(l.action)}</strong> · <span class="muted small">${esc(l.created_at)} (${esc(l.actor)})</span></div>
        <div class="muted small">${esc(l.details)}</div>
      </div>`
    )
    .join("");

  const customerContactLine = custInfo.email
    ? `<div class="muted small">Contact: ${esc(custInfo.email)} · ${esc(custInfo.phone || "-")} · ${esc(custInfo.address || "-")}</div>`
    : "";

  const customerFollowupSection =
    !isAdjuster && (claim.completeness_score < 100 || claim.reviewer_status === "Request Documents")
      ? `
      <div style="margin-top:1rem; padding:0.9rem; border:1px solid #fde68a; background:#fffbeb; border-radius:10px;">
        <strong>Upload Missing Documents / Photos</strong>
        <p class="muted small" style="margin:0.25rem 0 0.5rem 0;">
          Uploading your missing invoice or photos automatically recalculates completeness and notifies the adjuster.
        </p>
        <input id="followup-doc" type="file" accept=".pdf,.txt" style="margin-bottom:0.45rem;" />
        <input id="followup-photos" type="file" accept=".jpg,.jpeg,.png" multiple style="margin-bottom:0.45rem;" />
        <input id="followup-note" type="text" placeholder="Optional note (e.g., Attached repair invoice)" style="margin-bottom:0.55rem;" />
        <button type="button" class="btn btn-primary btn-sm" onclick="submitFollowup('${esc(claim.claim_code)}')">
          Upload &amp; Re-Verify Claim
        </button>
      </div>`
      : "";

  const adjusterDecisionSection = isAdjuster
    ? `
      <div style="margin-top:1rem; padding-top:0.9rem; border-top:1px solid var(--border);">
        <div class="section-label">Adjuster Decision</div>
        <div class="grid-equal">
          <div>
            <label for="dec-status">Decision</label>
            <select id="dec-status">
              ${["Pending Review", "Approved", "Request Documents", "Escalated to SIU", "Rejected"]
                .map((s) => `<option value="${s}" ${claim.reviewer_status === s ? "selected" : ""}>${s}</option>`)
                .join("")}
            </select>
          </div>
          <div>
            <label for="dec-payout">Approved Payout (Rs.)</label>
            <input id="dec-payout" type="number" value="${claim.approved_payout ?? claim.net_payout_estimate ?? 0}" min="0" />
          </div>
        </div>
        <label for="dec-notes">Adjuster Remarks</label>
        <textarea id="dec-notes" rows="2" placeholder="Add verification remarks or document request...">${esc(claim.reviewer_notes)}</textarea>
        <div class="btn-row">
          <button type="button" class="btn btn-primary btn-sm" onclick="saveDecision('${esc(claim.claim_code)}')">Save Decision</button>
          <a href="${pdfUrl}" target="_blank" class="btn btn-sm">Download Settlement PDF</a>
        </div>
        <details style="margin-top:0.75rem;">
          <summary class="muted small" style="cursor:pointer;">Customer Follow-Up Email Draft</summary>
          <textarea rows="6" style="margin-top:0.4rem;" readonly>${esc(claim.followup_draft || "")}</textarea>
        </details>
      </div>`
    : `
      <div class="btn-row">
        <a href="${pdfUrl}" target="_blank" class="btn btn-sm">Download Official Notice PDF</a>
      </div>`;

  return `
    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
        <div>
          <code style="font-size:0.92rem;">${esc(claim.claim_code)}</code>
          <span class="badge ${badgeClass(claim.reviewer_status)}" style="margin-left:0.35rem;">${esc(claim.reviewer_status)}</span>
        </div>
        <span class="muted small">${esc(claim.ai_engine)}</span>
      </div>

      <div class="stepper">
        <div class="step done">1. Submitted</div>
        <div class="step done">2. Automated Triage</div>
        <div class="step ${inReview ? "done" : ""}">3. Adjuster Review</div>
        <div class="step ${isSettled ? "done" : ""}">4. Settled</div>
      </div>

      <div class="policy-box">
        <strong>${esc(claim.holder_name)}</strong> · Policy <code>${esc(claim.policy_id)}</code> (${esc(claim.claim_category)})
        ${customerContactLine}
        <div style="margin-top:0.25rem;">
          Claimed: <strong>${esc(claim.estimated_cost)}</strong> · Deductible: ${formatMoney(claim.deductible)} ·
          Net Est. Payout: <strong>${formatMoney(claim.net_payout_estimate)}</strong> · Completeness: <strong>${claim.completeness_score}%</strong>
        </div>
        <div>System Route: <strong>${esc(claim.recommended_route)}</strong></div>
      </div>

      <div style="margin-top:0.85rem;">
        <div class="section-label">Claim Summary</div>
        <div>${esc(claim.claim_summary)}</div>
        ${claim.reviewer_notes ? `<div class="muted small" style="margin-top:0.35rem;"><strong>Adjuster Note:</strong> ${esc(claim.reviewer_notes)}</div>` : ""}
      </div>

      <div class="grid-equal" style="margin-top:0.85rem;">
        <div>
          <div class="section-label">Document Checklist</div>
          <div style="font-size:0.85rem;">${checklistHtml}</div>
        </div>
        <div>
          <div class="section-label">Findings &amp; Risks</div>
          <ul style="margin:0; padding-left:1.1rem; font-size:0.83rem;">${findingsHtml || "<li>None</li>"}</ul>
        </div>
      </div>

      ${filesHtml}
      ${photosHtml}
      ${customerFollowupSection}

      <div style="margin-top:1rem;">
        <div class="section-label">Audit Trail</div>
        <div class="timeline">${timelineHtml}</div>
      </div>

      ${adjusterDecisionSection}
    </div>`;
}

async function submitFollowup(claimCode) {
  try {
    const fd = new FormData();
    fd.append("note", document.getElementById("followup-note").value);
    const doc = document.getElementById("followup-doc").files[0];
    if (doc) fd.append("document", doc);
    for (const ph of document.getElementById("followup-photos").files) {
      fd.append("photos", ph);
    }

    const resp = await apiFetch(`/api/claims/${encodeURIComponent(claimCode)}/followup`, {
      method: "POST",
      body: fd,
    });
    const data = await resp.json();
    document.getElementById("cust-claim-detail").innerHTML = renderClaimDetailHtml(data.claim, false);
    showToast(`Follow-up uploaded! Completeness is now ${data.claim.completeness_score}%.`);
    await loadClaims();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveDecision(claimCode) {
  try {
    const payload = {
      decision: document.getElementById("dec-status").value,
      approved_payout: Number(document.getElementById("dec-payout").value || 0),
      notes: document.getElementById("dec-notes").value,
    };
    const resp = await apiFetch(`/api/claims/${encodeURIComponent(claimCode)}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    document.getElementById("adj-claim-detail").innerHTML = renderClaimDetailHtml(data.claim, true);
    showToast(`Saved decision '${payload.decision}' for ${claimCode}.`);
    await loadClaims();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function uploadBatchCsv(input) {
  const file = input.files[0];
  if (!file) return;
  try {
    const fd = new FormData();
    fd.append("use_sample", "false");
    fd.append("engine_mode", state.engineMode);
    fd.append("file", file);
    const resp = await apiFetch("/api/claims/batch", { method: "POST", body: fd });
    const data = await resp.json();
    showToast(`CSV triaged ${data.count} claims!`);
    input.value = "";
    await loadClaims();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function exportQueueCsv() {
  try {
    const resp = await apiFetch("/api/claims/export/csv");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "smartclaim_queue.csv";
    a.click();
    URL.revokeObjectURL(url);
  } catch (err) {
    showToast(err.message, true);
  }
}

/* ---------- Policy Q&A ---------- */
function setQaQuestion(q) {
  document.getElementById("qa-question").value = q;
}

async function askPolicyQa() {
  const out = document.getElementById("qa-answer");
  out.textContent = "Checking policy clause...";
  try {
    const resp = await apiFetch("/api/policy-qa", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        policy_clause: document.getElementById("qa-clause").value,
        question: document.getElementById("qa-question").value,
        engine_mode: state.engineMode,
      }),
    });
    const data = await resp.json();
    out.innerHTML = `<div style="white-space:pre-wrap;">${esc(data.answer)}</div>
      <div class="muted small" style="margin-top:0.75rem;">Engine: ${esc(data.engine)}</div>`;
  } catch (err) {
    out.textContent = err.message;
  }
}

initApp();
