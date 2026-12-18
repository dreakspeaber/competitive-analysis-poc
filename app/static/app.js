// The whole UI: sign in, then a dashboard that calls the API with the bearer token.
"use strict";

const TOKEN_KEY = "ca_token";
const POLL_MS = 3000;
const TERMINAL = new Set(["completed", "failed"]);
const PRIORITY_LABELS = {
  pricing: "Pricing", features: "Features", positioning: "Positioning",
  target_customers: "Target customers", go_to_market: "Go-to-market",
};

const $ = (sel, root = document) => root.querySelector(sel);

const state = {
  me: null,
  gmail: null,        // email account, or null when none is connected
  jobs: [],
  selectedId: null,
  recipients: {},     // job id -> addresses added in this browser, not yet sent to
  reportOpen: false,
  sending: false,
  pollTimer: null,
};

// --- API ---------------------------------------------------------------------

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

function errorText(body, status) {
  const d = body && body.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) {
    return d.map((e) => {
      const field = (e.loc || []).filter((p) => p !== "body").join(".");
      return field ? `${field}: ${e.msg}` : e.msg;
    }).join("; ");
  }
  return `Request failed (${status})`;
}

async function api(path, { method = "GET", body, raw = false } = {}) {
  const headers = {};
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 401 && token && !path.startsWith("/auth/login")) {
    signedOut("Your session ended. Sign in again.");
    throw new ApiError(401, "Signed out");
  }
  if (raw && res.ok) return res.text();
  const text = await res.text();
  const data = text ? (() => { try { return JSON.parse(text); } catch { return text; } })() : null;
  if (!res.ok) throw new ApiError(res.status, errorText(data, res.status));
  return data;
}

// --- Small helpers -----------------------------------------------------------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

const badge = (status) => el("span", { class: `badge ${status}` }, status);

function ago(iso) {
  if (!iso) return "";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

const fullTime = (iso) => (iso ? new Date(iso).toLocaleString() : "");

function duration(fromIso, toIso) {
  if (!fromIso) return "";
  const s = Math.max(0, Math.round(((toIso ? new Date(toIso) : new Date()) - new Date(fromIso)) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

function jobTitle(job) {
  const r = job.request || {};
  const comps = (r.competitors || []).map((c) => c.name).join(", ");
  return `${r.company ? r.company.name : "?"} vs ${comps}`;
}

let toastTimer;
function toast(message) {
  const t = $("#toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
}

function showError(node, message) {
  node.textContent = message || "";
  node.hidden = !message;
}

const validEmail = (v) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v);

// --- Sign in / sign up -------------------------------------------------------

let signupMode = false;

function setAuthMode(signup) {
  signupMode = signup;
  $("#auth-subtitle").textContent = signup ? "Create a customer account." : "Sign in to your customer account.";
  $("#auth-submit").textContent = signup ? "Create account" : "Sign in";
  $("#auth-switch-text").textContent = signup ? "Already have an account?" : "New here?";
  $("#auth-switch").textContent = signup ? "Sign in" : "Create an account";
  const pw = $("#auth-form").password;
  pw.minLength = signup ? 8 : 1;
  pw.autocomplete = signup ? "new-password" : "current-password";
  pw.placeholder = signup ? "At least 8 characters" : "";
  showError($("#auth-error"), "");
}

async function onAuthSubmit(e) {
  e.preventDefault();
  const form = e.target;
  const creds = { name: form.name.value.trim(), password: form.password.value };
  const button = $("#auth-submit");
  button.disabled = true;
  showError($("#auth-error"), "");
  try {
    if (signupMode) await api("/auth/signup", { method: "POST", body: creds });
    const tok = await api("/auth/login", { method: "POST", body: creds });
    localStorage.setItem(TOKEN_KEY, tok.access_token);
    form.reset();
    await enterDashboard();
  } catch (err) {
    showError($("#auth-error"), err.message);
  } finally {
    button.disabled = false;
  }
}

function signedOut(message) {
  localStorage.removeItem(TOKEN_KEY);
  clearInterval(state.pollTimer);
  Object.assign(state, { me: null, gmail: null, jobs: [], selectedId: null, recipients: {}, reportOpen: false });
  $("#dash-view").hidden = true;
  $("#auth-view").hidden = false;
  setAuthMode(false);
  if (message) showError($("#auth-error"), message);
  $("#auth-form").name.focus();
}

async function logout() {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* the token may already be gone */ }
  signedOut();
}

// --- Dashboard ---------------------------------------------------------------

async function enterDashboard() {
  state.me = await api("/me");
  $("#who").textContent = state.me.name;
  $("#auth-view").hidden = true;
  $("#dash-view").hidden = false;
  await Promise.all([loadGmail(), loadJobs()]);
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(poll, POLL_MS);
}

async function poll() {
  if (document.hidden) return;
  const active = state.jobs.some((j) => !TERMINAL.has(j.status) || j.emails.some((m) => m.status === "pending"));
  $("#poll-note").textContent = active ? "Updating live" : "";
  if (active) await loadJobs().catch(() => {});
  if (state.connecting) await loadGmail().catch(() => {});
}

// --- Gmail -------------------------------------------------------------------

async function loadGmail() {
  try {
    state.gmail = await api("/me/email-account");
  } catch (err) {
    if (err.status !== 404) throw err;
    state.gmail = null;
  }
  if (state.connecting && state.gmail && state.gmail.status === "active") {
    state.connecting = false;
    toast(`Gmail connected: ${state.gmail.sender_email}`);
  }
  renderGmail();
  renderJobForm();
  renderDetail();
}

function renderGmail() {
  const body = $("#gmail-body");
  const g = state.gmail;
  const active = g && g.status === "active";
  body.replaceChildren(
    active
      ? el("div", {},
          el("p", { class: "row" }, badge("active"), el("strong", {}, g.sender_email)),
          el("p", { class: "muted small" }, "Reports are sent from this address."),
          el("button", { type: "button", class: "danger small", onclick: disconnectGmail }, "Disconnect"))
      : el("div", {},
          g ? el("p", { class: "row" }, badge(g.status), g.sender_email) : null,
          g && g.last_error ? el("p", { class: "error" }, g.last_error) : null,
          el("p", { class: "muted small" }, state.connecting
            ? "Finish signing in to Google in the other tab. This updates by itself."
            : "Connect the Gmail account that should send your reports."),
          el("button", { type: "button", class: "primary", onclick: connectGmail, disabled: state.connecting },
            state.connecting ? "Waiting for Google…" : g ? "Reconnect Gmail" : "Connect Gmail"),
          state.connecting ? el("button", { type: "button", class: "link small", style: "margin-left:10px",
            onclick: () => { state.connecting = false; renderGmail(); } }, "Cancel") : null),
  );
}

async function connectGmail() {
  // Open the tab first, in the click, so pop-up blockers allow it; then point it at Google.
  const tab = window.open("about:blank", "_blank");
  try {
    const { authorization_url } = await api("/oauth/google/start", { method: "POST" });
    if (tab) tab.location = authorization_url; else window.location.assign(authorization_url);
    state.connecting = true;
    renderGmail();
  } catch (err) {
    if (tab) tab.close();
    toast(err.message);
  }
}

async function disconnectGmail() {
  if (!confirm(`Disconnect ${state.gmail.sender_email}? Reports can't be emailed until you connect again.`)) return;
  try {
    await api("/me/email-account", { method: "DELETE" });
    toast("Gmail disconnected");
  } catch (err) {
    toast(err.message);
  }
  await loadGmail();
}

// --- New job -----------------------------------------------------------------

function renderJobForm() {
  const form = $("#job-form");
  const connected = state.gmail && state.gmail.status === "active";
  $("#autosend-hint").hidden = connected || !form.send_on_complete.checked;
  form.recipient_email.placeholder = connected ? `To (not ${state.gmail.sender_email})` : "To";
  form.recipient_email.required = form.send_on_complete.checked;
}

async function onJobSubmit(e) {
  e.preventDefault();
  const f = e.target;
  const company = (name, site) => ({ name: name.value.trim(), website: site.value.trim() || null });
  const body = {
    company: company(f.company_name, f.company_website),
    competitors: [company(f.c1_name, f.c1_website), company(f.c2_name, f.c2_website)],
    priorities: [...f.querySelectorAll("input[name=priorities]:checked")].map((i) => i.value),
    send_on_complete: f.send_on_complete.checked,
    recipient_email: f.recipient_email.value.trim() || null,
  };
  const button = f.querySelector("button[type=submit]");
  button.disabled = true;
  showError($("#job-error"), "");
  try {
    const job = await api("/jobs", { method: "POST", body });
    f.reset();
    renderJobForm();
    state.selectedId = job.id;
    state.reportOpen = false;
    await loadJobs();
    toast(job.status === "failed" ? "The job could not start" : "Analysis started");
  } catch (err) {
    showError($("#job-error"), err.message);
  } finally {
    button.disabled = false;
  }
}

// --- Jobs list ---------------------------------------------------------------

async function loadJobs() {
  state.jobs = await api("/jobs");
  renderJobs();
  renderDetail();
}

function renderJobs() {
  const list = $("#jobs");
  if (!state.jobs.length) {
    list.replaceChildren(el("li", { class: "muted" }, "No analyses yet. Start one under New analysis."));
    return;
  }
  list.replaceChildren(...state.jobs.map((job) =>
    el("li", {
      class: `job${job.id === state.selectedId ? " selected" : ""}`,
      tabindex: "0",
      onclick: () => selectJob(job.id),
      onkeydown: (e) => { if (e.key === "Enter") selectJob(job.id); },
    },
      badge(job.status),
      el("span", { class: "title" }, jobTitle(job)),
      el("span", { class: "when", title: fullTime(job.created_at) }, ago(job.created_at)))));
}

function selectJob(id) {
  if (state.selectedId !== id) state.reportOpen = false;
  state.selectedId = id;
  renderJobs();
  renderDetail();
}

// --- Job detail --------------------------------------------------------------

function steps(job) {
  const order = ["queued", "running", "completed"];
  const failed = job.status === "failed";
  // A failed job stopped after the last step it reached.
  const reached = failed ? (job.started_at ? 1 : 0) : order.indexOf(job.status);
  return el("div", { class: "steps" }, order.map((name, i) => {
    let cls = "step";
    if (failed && i === reached + 1) return el("div", { class: "step bad" }, "failed");
    if (i < reached || (i === reached && job.status === "completed")) cls += " done";
    else if (i === reached && !failed) cls += " now";
    else if (i === reached && failed) cls += " done";
    return el("div", { class: cls }, name);
  }));
}

function recipientsFor(job) {
  // Addresses already used for this job, plus any added here.
  const set = new Set();
  if (job.recipient_email) set.add(job.recipient_email);
  for (const m of job.emails) set.add(m.recipient_email);
  for (const r of state.recipients[job.id] || []) set.add(r);
  return [...set];
}

function lastEmailTo(job, address) {
  const sent = job.emails.filter((m) => m.recipient_email === address);
  return sent[sent.length - 1];
}

let lastDetailKey = "";

function renderDetail() {
  const box = $("#detail");
  const job = state.jobs.find((j) => j.id === state.selectedId);
  if (!job) { box.hidden = true; lastDetailKey = ""; return; }
  box.hidden = false;

  // Polling calls this every few seconds: redraw only when something shown has changed, so an open
  // report keeps its scroll position. A running job's clock is part of the key, so it still ticks.
  const key = JSON.stringify([job, state.gmail, state.recipients[job.id], state.reportOpen, state.sending,
    TERMINAL.has(job.status) ? "" : duration(job.started_at || job.created_at)]);
  if (key === lastDetailKey) return;
  lastDetailKey = key;
  const oldInput = $("#detail .add-recipient input");
  const typed = oldInput ? oldInput.value : "";
  const hadFocus = oldInput && document.activeElement === oldInput;

  const r = job.request || {};
  const priorities = (r.priorities || []).map((p) => PRIORITY_LABELS[p] || p).join(", ") || "All dimensions";
  const done = job.status === "completed";
  const connected = state.gmail && state.gmail.status === "active";
  const recipients = recipientsFor(job);

  const recipientsSection = job.status === "failed" ? el("p", { class: "muted small" },
    "This job failed, so there is no report to send. Start a new analysis to try again.") : el("div", {},
    el("h3", {}, "Recipients"),
    !done ? el("p", { class: "muted small" }, "You can add recipients now and send once the report is ready.") : null,
    !connected ? el("p", { class: "hint" }, "Connect Gmail to send reports.") : null,
    el("div", { class: "chips" }, recipients.length ? recipients.map((addr) => {
      const last = lastEmailTo(job, addr);
      const removable = !last && (state.recipients[job.id] || []).includes(addr);
      return el("span", { class: "chip" },
        addr,
        last ? badge(last.status) : null,
        removable ? el("button", { type: "button", title: "Remove", "aria-label": `Remove ${addr}`,
          onclick: () => removeRecipient(job.id, addr) }, "×") : el("span", { style: "width:4px" }));
    }) : el("span", { class: "muted small" }, "No recipients yet.")),
    el("form", { class: "add-recipient", onsubmit: (e) => addRecipient(e, job.id) },
      el("input", { name: "email", type: "email", placeholder: "name@company.com", required: true, maxlength: "254" }),
      el("button", { type: "submit" }, "Add")),
    el("div", { class: "row", style: "margin-top:10px" },
      el("button", {
        type: "button", class: "primary",
        disabled: !done || !connected || !recipients.length || state.sending,
        onclick: () => sendReport(job, recipients),
      }, state.sending ? "Sending…" : unsentCount(job, recipients) && unsentCount(job, recipients) < recipients.length
        ? `Send to ${unsentCount(job, recipients)} new`
        : `Send to ${recipients.length || ""} recipient${recipients.length === 1 ? "" : "s"}`),
      unsentCount(job, recipients) && unsentCount(job, recipients) < recipients.length
        ? el("button", { type: "button", class: "small", disabled: !done || !connected || state.sending,
            onclick: () => sendReport(job, recipients, true) }, "Resend to all") : null));

  const history = job.emails.length ? el("div", {},
    el("h3", {}, "Email history"),
    el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "To"), el("th", {}, "Status"), el("th", {}, "When"), el("th", {}, "Detail"))),
      el("tbody", {}, [...job.emails].reverse().map((m) => el("tr", {},
        el("td", {}, m.recipient_email),
        el("td", {}, badge(m.status)),
        el("td", { title: fullTime(m.sent_at || m.created_at) }, ago(m.sent_at || m.created_at)),
        el("td", { class: m.error_message ? "err" : "" }, m.error_message || (m.sender_email ? `from ${m.sender_email}` : ""))))))) : null;

  box.replaceChildren(...[
    el("div", { class: "card-head" },
      el("h2", {}, jobTitle(job)),
      badge(job.status)),
    steps(job),
    el("dl", { class: "meta" },
      el("dt", {}, "Focus"), el("dd", {}, priorities),
      el("dt", {}, "Started"), el("dd", { title: fullTime(job.created_at) }, `${ago(job.created_at)}`),
      el("dt", {}, TERMINAL.has(job.status) ? "Took" : "Running for"),
      el("dd", {}, duration(job.started_at || job.created_at, job.finished_at)),
      job.send_on_complete ? [el("dt", {}, "Auto-send"), el("dd", {}, `to ${job.recipient_email || "your Gmail"} when ready`)] : null,
      job.error_message ? [el("dt", {}, "Error"), el("dd", { class: "error" }, job.error_message)] : null),
    done ? el("div", { class: "row", style: "margin-top:12px" },
      el("button", { type: "button", onclick: () => toggleReport(job) }, state.reportOpen ? "Hide report" : "View report"),
      el("button", { type: "button", class: "link", onclick: () => downloadReport(job) }, "Download HTML")) : null,
    state.reportOpen && done ? el("iframe", { class: "report-frame", id: "report-frame", sandbox: "", title: "Report" }) : null,
    recipientsSection,
    history,
  ].filter(Boolean));  // replaceChildren would print null as text
  const input = $("#detail .add-recipient input");
  if (input && typed) input.value = typed;
  if (input && hadFocus) input.focus();
  if (state.reportOpen && done) fillReport(job);
}

const unsentCount = (job, recipients) => recipients.filter((a) => {
  const last = lastEmailTo(job, a);
  return !last || last.status === "failed";
}).length;

function addRecipient(e, jobId) {
  e.preventDefault();
  const addr = e.target.email.value.trim().toLowerCase();
  if (!validEmail(addr)) { toast("That doesn't look like an email address"); return; }
  const job = state.jobs.find((j) => j.id === jobId);
  if (recipientsFor(job).includes(addr)) { toast("Already a recipient"); return; }
  e.target.email.value = "";
  (state.recipients[jobId] ||= []).push(addr);
  renderDetail();
  const input = $("#detail .add-recipient input");
  if (input) input.focus();
}

function removeRecipient(jobId, addr) {
  state.recipients[jobId] = (state.recipients[jobId] || []).filter((a) => a !== addr);
  renderDetail();
}

async function sendReport(job, recipients, all = false) {
  // The API sends to one address per call, so send to each in turn.
  const targets = all ? recipients : recipients.filter((a) => {
    const last = lastEmailTo(job, a);
    return !last || last.status === "failed";
  });
  const list = targets.length ? targets : recipients;
  state.sending = true;
  renderDetail();
  let ok = 0;
  const failures = [];
  for (const addr of list) {
    try {
      const email = await api(`/jobs/${job.id}/send`, { method: "POST", body: { recipient_email: addr } });
      if (email.status === "sent") ok += 1; else failures.push(`${addr}: ${email.error_message || email.status}`);
    } catch (err) {
      failures.push(`${addr}: ${err.message}`);
    }
  }
  state.sending = false;
  state.recipients[job.id] = [];
  await loadJobs();
  toast(failures.length ? `Sent ${ok} of ${list.length}. ${failures[0]}` : `Report sent to ${ok} recipient${ok === 1 ? "" : "s"}`);
}

const reportCache = {};

async function fillReport(job) {
  const frame = $("#report-frame");
  if (!frame) return;
  try {
    reportCache[job.id] ||= await api(`/jobs/${job.id}/report?format=html`, { raw: true });
    if (frame.srcdoc !== reportCache[job.id]) frame.srcdoc = reportCache[job.id];
  } catch (err) {
    frame.srcdoc = `<p style="font-family:sans-serif;color:#b42318">${err.message.replace(/[<&]/g, "")}</p>`;
  }
}

function toggleReport() {
  state.reportOpen = !state.reportOpen;
  renderDetail();
}

async function downloadReport(job) {
  try {
    const html = reportCache[job.id] ||= await api(`/jobs/${job.id}/report?format=html`, { raw: true });
    const a = el("a", { href: URL.createObjectURL(new Blob([html], { type: "text/html" })), download: `report-${job.id.slice(0, 8)}.html` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  } catch (err) {
    toast(err.message);
  }
}

// --- Start -------------------------------------------------------------------

$("#auth-form").addEventListener("submit", onAuthSubmit);
$("#auth-switch").addEventListener("click", () => setAuthMode(!signupMode));
$("#logout").addEventListener("click", logout);
$("#job-form").addEventListener("submit", onJobSubmit);
$("#job-form").send_on_complete.addEventListener("change", renderJobForm);
window.addEventListener("focus", () => { if (state.me) loadGmail().catch(() => {}); });
document.addEventListener("visibilitychange", () => { if (!document.hidden && state.me) poll(); });

(async () => {
  if (localStorage.getItem(TOKEN_KEY)) {
    try { await enterDashboard(); return; } catch { /* fall through to sign in */ }
  }
  if ($("#auth-view").hidden) signedOut();  // a 401 above already showed the sign-in screen with its reason
})();
