"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const safe = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[character]);
const token = () => sessionStorage.getItem("pem-workspace-token") || "";
const about = async () => api("/api/site");
const numberFormat = new Intl.NumberFormat();
const timestamp = value => {
  if (!value) return "";
  const date = new Date(typeof value === "number" ? value * 1000 :
    value.endsWith("Z") || /[+-]\d\d:\d\d$/.test(value) ? value : value.replace(" ", "T") + "Z");
  return Number.isNaN(date.valueOf()) ? "" : new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium", timeStyle: "short"
  }).format(date);
};

const statuses = {
  pending: "Awaiting owner review", started: "Accepted by owner", declined: "Declined",
  queued: "Queued", running: "Running", waiting_dependency: "Waiting on dependency",
  awaiting_clarification: "Needs a decision", ready_for_pr: "Ready for pull request",
  pr_created: "PR opened", completed: "Completed", partial: "Partially completed", failed: "Failed",
  paused: "Paused", canceled: "Canceled", answered: "Confirmed, waiting to resume", applied: "Decision applied",
  awaiting_answer: "Awaiting answer", pending_review: "Manager reviewing",
  discord_awaiting_reply: "Discord message delivered, awaiting a linked reply",
  discord_confirmed: "Discord reply confirmed",
  discord_expired: "Discord reply window expired",
  voice_confirmation_pending: "Spoken choice awaiting confirmation",
  voice_delivery_uncertain: "SIP call delivery uncertain",
  voice_failed: "SIP call failed",
  voice_unresolved: "No choice resolved from the SIP call",
};
const statusLabel = value => statuses[value] || String(value || "Pending").replaceAll("_", " ");
const statusTone = value => {
  if (["completed", "pr_created", "applied", "started"].includes(value)) return "positive";
  if (["failed", "declined", "canceled"].includes(value)) return "negative";
  if (["awaiting_clarification", "awaiting_answer", "waiting_dependency", "paused", "pending"].includes(value)) return "waiting";
  return "neutral";
};
const statusMark = value => `<span class="status ${statusTone(value)}"><span aria-hidden="true"></span>${safe(statusLabel(value))}</span>`;
const issueURL = (repo, issue) => `https://github.com/${repo}/issues/${issue}`;
const maxDefault = 5;

async function api(path, options = {}) {
  const headers = {Accept: "application/json"};
  if (options.owner && token()) headers.Authorization = "Bearer " + token();
  if (options.data) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, {headers, method: options.data ? "POST" : "GET",
      body: options.data ? JSON.stringify(options.data) : undefined});
  } catch {
    throw new Error("Could not connect to the workspace. Check the connection and retry.");
  }
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "The request could not be completed.");
    error.status = response.status;
    throw error;
  }
  return data;
}

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const input = document.createElement("textarea");
  input.value = text;
  input.className = "copy-buffer";
  const prior = document.activeElement;
  document.body.append(input);
  input.select();
  const copied = document.execCommand("copy");
  input.remove();
  if (prior) prior.focus();
  if (!copied) throw new Error("Copy is unavailable.");
}

function activateCopy() {
  for (const figure of document.querySelectorAll(".command")) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "copy-button";
    button.textContent = "Copy";
    button.addEventListener("click", async () => {
      try {
        await copyText($("code", figure).textContent);
        button.textContent = "Copied";
      } catch {
        button.textContent = "Select text to copy";
      }
    });
    $("figcaption", figure).append(button);
  }
}

function navigation() {
  const routes = {home: "/", demo: "/demo", runs: "/runs", setup: "/setup"};
  const masthead = $(".masthead");
  const anchor = $(`nav a[href="${routes[document.body.dataset.view]}"]`, masthead);
  if (anchor) anchor.setAttribute("aria-current", "page");

}

async function demo() {
  const info = await about();
  const form = $("#repo-form"), repository = $("#repository"), prompt = $("#prompt");
  const issuesNode = $("#issues"), repoMessage = $("#repo-message"), submit = $("#submit-request");
  const lookupForm = $("#issue-lookup"), selectAll = $("#select-all");
  const approved = new Set();
  const max = info.max_issues || maxDefault;
  let owner = false, ownerRepo = "", repo = "", loadedURL = "", issues = [], selected = new Set(), reviewKey = "", busy = false;
  if (info.owner_available && token()) {
    try {
      const session = await api("/api/session", {owner: true});
      owner = Boolean(session.ready);
      ownerRepo = session.policy_repo || "";
      for (const issue of session.approved_issues) approved.add(issue);
      if (session.policy_repo) repository.value = "https://github.com/" + session.policy_repo;
    } catch { /* Public discovery remains available if the private socket is down. */ }
  }
  if (owner) {
    $("#submission-scope").textContent = "This owner workspace submits selected issues through the private agent socket.";
    $("#start-confirm").hidden = false;
    submit.textContent = "Start delegation";
  }

  const permitted = issue => !owner || (repo.toLowerCase() === ownerRepo.toLowerCase() && approved.has(issue));

  function updateSelection() {
    const selectable = issues.filter(issue => permitted(issue.number));
    const count = selected.size;
    $("#selection").textContent = `${count} of ${max} issues selected`;
    selectAll.textContent = count ? "Clear selection" : selectable.length > max ? `Select first ${max}` : "Select backlog";
    selectAll.disabled = !selectable.length || busy;
    submit.disabled = !count || busy || !prompt.value.trim() || repository.value.trim() !== loadedURL
      || (owner && !$("#approve-run").checked);
    for (const box of issuesNode.querySelectorAll("input[type=checkbox]")) {
      const issue = Number(box.value);
      box.disabled = busy || !permitted(issue) || (count >= max && !selected.has(issue));
    }
  }

  function renderIssues() {
    $("#issue-toolbar").hidden = !repo;
    issuesNode.innerHTML = issues.length ? `<ul class="issue-list">${issues.map(issue => `
      <li class="issue-row">
        <label class="issue-select"><input type="checkbox" value="${issue.number}" aria-label="Select issue #${issue.number} ${safe(issue.title)}" ${selected.has(issue.number) ? "checked" : ""}></label>
        <details>
          <summary><span class="issue-topline"><span class="issue-id">#${issue.number}</span><span class="issue-title">${safe(issue.title)}</span></span>
          <span class="issue-meta">${safe(numberFormat.format(issue.comments || 0))} comments${issue.labels.length ? " · " + safe(issue.labels.join(", ")) : ""}
          ${!permitted(issue.number) ? " · Approval required" : ""}</span></summary>
          <div class="issue-description"><p>${safe(issue.body || "No description provided.")}</p><a href="${safe(issue.url)}">Open on GitHub</a>
          ${issue.updated ? `<small>Updated ${safe(timestamp(issue.updated))}</small>` : ""}</div>
        </details>
      </li>`).join("")}</ul>` : '<div class="empty-state">No open issues were returned for this repository.</div>';
    updateSelection();
  }

  async function load(number) {
    if (busy) return;
    busy = true;
    const address = repository.value.trim();
    if (!number) {
      selected = new Set();
      issues = [];
      repo = "";
      $("#issue-toolbar").hidden = true;
      issuesNode.replaceChildren();
    }
    updateSelection();
    repoMessage.textContent = number ? `Looking up issue #${number}…` : "Loading GitHub issues…";
    $("#load-issues").disabled = true;
    try {
      const query = new URLSearchParams({repository: address, scope: owner ? "owner" : "public"});
      if (number) query.set("number", number);
      const data = await api("/api/issues?" + query, {owner});
      if (address !== repository.value.trim()) {
        repoMessage.textContent = "The URL changed. Load issues for the new repository.";
        return;
      }
      loadedURL = address;
      repo = data.repository;
      if (number) {
        issues = [...data.issues, ...issues.filter(issue => issue.number !== Number(number))];
        if (selected.size < max && permitted(Number(number))) selected.add(Number(number));
      } else {
        issues = data.issues;
      }
      repoMessage.textContent = number ? `Issue #${number} loaded.` :
        `${issues.length} open ${issues.length === 1 ? "issue" : "issues"} from ${repo}.`;
      renderIssues();
    } catch (error) {
      repoMessage.textContent = error.message;
    } finally {
      busy = false;
      $("#load-issues").disabled = false;
      updateSelection();
    }
  }

  async function selectExample() {
    if (busy) return;
    if (!owner) repository.value = info.example;
    else if (ownerRepo) repository.value = "https://github.com/" + ownerRepo;
    prompt.value = info.prompt;
    if (!repository.value) return;
    await load();
    if (!owner && repo && !issues.some(issue => issue.number === info.example_issue)) {
      await load(info.example_issue);
      if (!selected.size && issues.length) repoMessage.textContent = "The example issue is unavailable. Another open issue is selected below.";
    }
    if (!owner && !selected.size && issues.length) {
      selected.add(issues.find(issue => issue.number === info.example_issue)?.number || issues[0].number);
      renderIssues();
    }
    if (!owner && selected.size) {
      const first = issues.find(issue => selected.has(issue.number));
      if (first && first !== issues[0]) {
        issues = [first, ...issues.filter(issue => issue !== first)];
        renderIssues();
      }
    }
  }

  form.addEventListener("submit", event => { event.preventDefault(); load(); });
  lookupForm.addEventListener("submit", event => {
    event.preventDefault();
    if (repository.value.trim() === loadedURL) load($("#issue-number").value);
  });
  $("#use-example").addEventListener("click", selectExample);
  issuesNode.addEventListener("change", event => {
    if (event.target.type !== "checkbox") return;
    const issue = Number(event.target.value);
    if (event.target.checked) selected.add(issue);
    else selected.delete(issue);
    reviewKey = "";
    updateSelection();
  });
  selectAll.addEventListener("click", () => {
    selected = selected.size ? new Set() : new Set(issues.filter(issue => permitted(issue.number))
      .slice(0, max).map(issue => issue.number));
    reviewKey = "";
    renderIssues();
  });
  for (const input of [repository, prompt, $("#approve-run")]) {
    input.addEventListener("input", () => { reviewKey = ""; updateSelection(); });
  }
  $("#request-form").addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled || busy) return;
    busy = true;
    updateSelection();
    $("#request-error").textContent = owner ? "Submitting to the private agent…" : "Saving the request…";
    const data = {repository: repository.value.trim(), issues: [...selected], prompt: prompt.value};
    if (owner) {
      reviewKey ||= [...crypto.getRandomValues(new Uint8Array(16))].map(x => x.toString(16).padStart(2, "0")).join("");
      Object.assign(data, {confirmed: true, idempotency_key: reviewKey});
    }
    try {
      const result = await api(owner ? "/api/owner/runs" : "/api/requests", {owner, data});
      if (!owner) {
        try { sessionStorage.setItem("pem-latest-request", result.id); } catch { /* The receipt URL still works. */ }
      }
      location.assign(owner ? "/runs/" + result.id : "/runs/request/" + result.id);
    } catch (error) {
      $("#request-error").textContent = error.message;
      busy = false;
      updateSelection();
    }
  });
  if (!owner) await selectExample();
  else if (repository.value) await load();
}

function failure(element, error, retry) {
  element.innerHTML = `<div class="empty-state"><h2>Connection unavailable</h2><p>${safe(error.message)}</p>
    <button class="button button-secondary" type="button" id="retry">Retry</button></div>`;
  $("#retry", element).addEventListener("click", retry);
}

function ownerLogin(container, next) {
  container.innerHTML = `<div class="empty-state owner-login"><h2>Connect your agent</h2>
    <p>Enter the access code printed by your local owner workspace.</p>
    <form id="login-form"><label for="owner-key">Owner access code</label><div class="input-action">
      <input id="owner-key" type="password" autocomplete="off" required maxlength="128">
      <button class="button button-dark" type="submit">Connect</button>
    </div><p class="field-message" role="status" id="login-error"></p></form>
    <a href="/setup#browser">Connection instructions</a></div>`;
  $("#login-form").addEventListener("submit", async event => {
    event.preventDefault();
    sessionStorage.setItem("pem-workspace-token", $("#owner-key").value.trim());
    try {
      await api("/api/session", {owner: true});
      next();
    } catch (error) {
      sessionStorage.removeItem("pem-workspace-token");
      $("#login-error").textContent = error.message;
    }
  });
}

async function receipt(container, id) {
  const title = $("#run-title"), subtitle = $("#run-subtitle");
  title.textContent = "Delegation request";
  subtitle.textContent = "Follow the status of the request you submitted.";
  try {
    const item = await api("/api/requests/" + id);
    const status = {pending: "Awaiting owner review", started: "Accepted by an operator", declined: "Declined by an operator"}[item.status];
    container.innerHTML = `<div class="receipt-layout"><article class="receipt">
      <div class="section-heading"><h2>${safe(item.repository)}</h2>${statusMark(item.status)}</div>
      <div class="receipt-issues">${item.issues.map(issue => `<a href="${safe(issueURL(item.repository, issue))}">#${issue} on GitHub</a>`).join("")}</div>
      <h3>Delegation prompt</h3><p class="preserve-text">${safe(item.prompt)}</p>
      <div class="receipt-time">Submitted ${safe(timestamp(item.created))}</div></article>
      <aside class="request-panel"><h2>Review status</h2><p><strong>${safe(status)}</strong></p>
      <p>${item.status === "pending" ? "Your request is saved. An operator checks the repository, issue scope, and test policy before any worker starts." :
        item.status === "started" ? "An operator accepted the request. Execution details are visible in the owner workspace." :
        "This request was closed before a worker started."}</p>
      <button class="button button-secondary" id="refresh-receipt" type="button">Refresh status</button>
      <a class="return-link" href="/demo">Prepare another request</a></aside></div>`;
    $("#refresh-receipt").addEventListener("click", () => receipt(container, id));
  } catch (error) {
    failure(container, error, () => receipt(container, id));
  }
}

async function indexRuns(container) {
  try {
    const [listing, inbox] = await Promise.all([
      api("/api/owner/runs", {owner: true}), api("/api/owner/inbox", {owner: true})
    ]);
    container.innerHTML = `<div class="section-heading"><h2>Delegations</h2><a class="button button-primary" href="/demo">New delegation</a></div>
      ${listing.runs.length ? `<ul class="run-list">${listing.runs.map(run => `
        <li><a href="/runs/${safe(run.id)}"><strong>${safe(run.repository)}</strong>
          <small>${safe(timestamp(run.created_at))}</small>${statusMark(run.status)}</a></li>`).join("")}</ul>` :
        '<p class="empty-state">There are no delegations in this agent profile yet.</p>'}
      <section class="inbox"><h2>Public requests</h2>
      ${inbox.requests.length ? inbox.requests.map(item => `<article class="inbox-entry">
        <h3>${safe(item.repository)} <small>${item.issues.map(n => "#" + n).join(", ")}</small></h3>
        <p class="preserve-text">${safe(item.prompt)}</p>
        <form data-inbox="${safe(item.id)}"><label class="confirm-check"><input type="checkbox" required>I reviewed this exact request.</label>
        <div class="controls"><button class="button button-dark" type="submit" value="approve">Approve and start</button>
          <button class="button button-secondary" type="submit" value="decline">Decline</button></div>
        <p class="field-message" role="status"></p></form></article>`).join("") :
        '<p class="empty-state">No requests are awaiting review in this inbox.</p>'}</section>
      <button class="link-button" id="sign-out" type="button">Disconnect owner workspace</button>`;
    $("#sign-out").addEventListener("click", () => {
      sessionStorage.removeItem("pem-workspace-token");
      ownerLogin(container, () => indexRuns(container));
    });
    for (const form of container.querySelectorAll("[data-inbox]")) {
      form.addEventListener("submit", async event => {
        event.preventDefault();
        if (!event.submitter) return;
        const buttons = [...form.querySelectorAll("button")];
        buttons.forEach(button => { button.disabled = true; });
        try {
          const result = await api(`/api/owner/inbox/${form.dataset.inbox}/${event.submitter.value}`,
            {owner: true, data: {confirmed: true}});
          if (result.id) location.assign("/runs/" + result.id);
          else indexRuns(container);
        } catch (error) {
          $(".field-message", form).textContent = error.message;
          buttons.forEach(button => { button.disabled = false; });
        }
      });
    }
  } catch (error) {
    if (error.status === 401) ownerLogin(container, () => indexRuns(container));
    else failure(container, error, () => indexRuns(container));
  }
}

function questionHTML(question, repository) {
  const awaiting = question.status === "awaiting_answer";
  return `<article class="question">
    <div class="section-heading"><h3><a href="${safe(issueURL(repository, question.issue))}">Issue #${question.issue}</a></h3>${statusMark(question.status)}</div>
    <div class="question-body ${awaiting ? "question-awaiting" : ""}">
    <div><p class="question-text">${safe(question.question)}</p>
    ${question.context ? `<p class="preserve-text">${safe(question.context)}</p>` : ""}
    ${question.recommendation ? `<p class="recommendation"><strong>Manager recommendation</strong> ${safe(question.recommendation)}</p>` : ""}
    ${question.consequence ? `<p>${safe(question.consequence)}</p>` : ""}
    ${!awaiting && question.choice ? `<p class="decision"><strong>Confirmed choice</strong> ${safe(question.choice)}</p>` : ""}
    ${question.contact_status ? `<p class="communication">Outreach: ${safe(statusLabel(question.contact_status))}</p>` : ""}</div>
    ${awaiting ? `<form data-question="${safe(question.id)}">
      <fieldset><legend>Choose an option</legend>${question.options.map((option, index) =>
        `<label class="option"><input type="radio" name="choice" value="${index}" required><span>${safe(option)}</span></label>`).join("")}</fieldset>
      <button class="button button-primary" type="submit">Confirm choice</button><p role="status" class="field-message"></p>
    </form>` : ""}
    </div>
  </article>`;
}

function runHTML(run) {
  const successes = run.jobs.filter(job => job.pr_url).length;
  const verified = run.jobs.filter(job => job.verification === "passed").length;
  const failed = run.jobs.filter(job => job.status === "failed").length;
  const awaiting = run.questions.filter(item => item.status === "awaiting_answer");
  const answered = run.questions.filter(item => item.status !== "awaiting_answer");
  const outreach = run.events.filter(event => event.actor === "Outreach");
  const activity = run.events.filter(event => event.actor !== "Outreach");
  const manager = {waiting: "Waiting to plan", planning: "Planning the backlog", planned: "Schedule saved"}[run.manager];
  return `<div class="run-overview">
    <div><h2>${safe(run.repository)}</h2><p>Delegated ${safe(timestamp(run.created_at))}</p></div>
    <div>${statusMark(run.status)}<button class="button button-small button-secondary" id="refresh-run" type="button">Refresh</button></div>
    <div class="run-progress"><label for="delivery-progress">${successes} of ${run.jobs.length} pull requests opened</label><progress id="delivery-progress" max="${Math.max(run.jobs.length, 1)}" value="${successes}"></progress></div>
    ${run.supervisor_error ? `<p class="failure-note" role="status">Supervisor needs attention: ${safe(statusLabel(run.supervisor_error))}.</p>` : ""}
  </div>
  ${awaiting.length ? `<section class="clarifications"><h2>Decisions needed</h2>${awaiting.map(item => questionHTML(item, run.repository)).join("")}</section>` : ""}
  ${outreach.length ? `<section class="outreach-panel" aria-label="Phone and Discord outreach">
    <h2>Phone and Discord outreach</h2>
    <ul>${outreach.map(event => `<li><span><strong>${safe(event.label)}</strong> · Issue #${event.issue}</span>
      <time datetime="${safe(event.at)}">${safe(timestamp(event.at))}</time></li>`).join("")}</ul>
  </section>` : ""}
  <div class="execution-grid">
    <section><h2>Issues and results</h2><ul class="execution-list">${run.jobs.map(job => `
      <li><div class="section-heading"><a href="${safe(issueURL(run.repository, job.issue_number))}">Issue #${job.issue_number}</a>${statusMark(job.status)}</div>
      <p>${job.depends_on === null ? "Schedule pending" : job.depends_on.length ? "Depends on " + job.depends_on.map(issue => "#" + issue).join(", ") : "Independent issue"}</p>
      <div class="result-items"><span>Tests ${safe(job.verification)}</span>
      ${job.pr_url ? `<a href="${safe(job.pr_url)}">View pull request</a>` : ""}
      ${job.resumed ? "<span>Worker resumed</span>" : ""}</div>
      ${job.last_error ? `<p class="failure-note">${safe(statusLabel(job.last_error))}</p>` : ""}
      ${job.contact_status ? `<small>Outreach: ${safe(statusLabel(job.contact_status))}</small>` : ""}</li>`).join("")}</ul>
      <div class="execution-summary"><h3>Execution summary</h3><p>${successes} pull ${successes === 1 ? "request" : "requests"} opened,
      ${verified} ${verified === 1 ? "issue passed" : "issues passed"} independent tests${failed ? ` and ${failed} failed` : ""}.</p></div>
    </section>
    <section><h2>Activity timeline</h2><p class="manager-line"><strong>Manager</strong> ${safe(manager)}</p>
      ${activity.length ? `<ol class="timeline">${activity.map(event => `<li>
        <strong>${safe(event.label)}</strong><div>${safe(event.actor)}${event.issue ? " · #" + event.issue : ""}</div>
        <time datetime="${safe(event.at)}">${safe(timestamp(event.at))}</time></li>`).join("")}</ol>` :
        '<p class="empty-state">No timestamped activity has been recorded.</p>'}</section>
  </div>
  <section class="clarifications"><h2 id="confirmed-decisions" tabindex="-1">Confirmed decisions</h2>
    ${answered.length ? answered.map(item => questionHTML(item, run.repository)).join("") : '<p class="empty-state">No decisions have been confirmed for this run.</p>'}</section>`;
}

async function monitor(container, id) {
  const title = $("#run-title"), subtitle = $("#run-subtitle");
  title.textContent = "Execution dashboard";
  subtitle.textContent = "Live state from your private agent.";
  let serialized = "", timer;
  async function refresh(force = false) {
    clearTimeout(timer);
    try {
      const run = await api("/api/owner/runs/" + id, {owner: true});
      const state = JSON.stringify(run);
      if ((force || serialized !== state) && (force || !container.querySelector("form:focus-within"))) {
        serialized = state;
        container.innerHTML = '<a class="back-link" href="/runs">All delegations</a>' + runHTML(run);
        $("#refresh-run").addEventListener("click", () => refresh(true));
        for (const form of container.querySelectorAll("[data-question]")) {
          form.addEventListener("submit", async event => {
            event.preventDefault();
            const option = new FormData(form).get("choice");
            const question = run.questions.find(item => item.id === form.dataset.question);
            const confirm = $("button", form);
            confirm.disabled = true;
            try {
              await api(`/api/owner/runs/${id}/questions/${question.id}`, {
                owner: true, data: {choice: question.options[Number(option)], confirmed: true}
              });
              await refresh(true);
              $("#confirmed-decisions", container)?.focus();
            } catch (error) {
              $(".field-message", form).textContent = error.message;
              confirm.disabled = false;
            }
          });
        }
      }
      if (run.jobs.some(job => !["pr_created", "failed", "canceled"].includes(job.status))) {
        timer = setTimeout(refresh, 5000);
      }
    } catch (error) {
      serialized = "";
      if (error.status === 401) ownerLogin(container, () => monitor(container, id));
      else failure(container, error, () => refresh(true));
    }
  }
  await refresh(true);
}

async function runs() {
  const path = location.pathname, container = $("#runs-content");
  const id = path.split("/").at(-1);
  if (path.startsWith("/runs/request/")) return receipt(container, id);
  const info = await about();
  if (!info.owner_available) {
    const latest = sessionStorage.getItem("pem-latest-request");
    container.innerHTML = `<div class="empty-state"><h2>Private execution workspace</h2>
      <p>Connect your local agent to see worker state, tests, pull requests and clarification requests.</p>
      <div class="controls"><a class="button button-primary" href="/setup#browser">Connect your agent</a>
      ${/^[0-9a-f]{32}$/.test(latest || "") ? `<a class="button button-secondary" href="/runs/request/${latest}">View your request</a>` :
        '<a class="button button-secondary" href="/demo">Browse issues</a>'}</div></div>`;
    return;
  }
  const connect = () => path === "/runs" ? indexRuns(container) : monitor(container, id);
  if (token()) return connect();
  ownerLogin(container, connect);
}

navigation();
activateCopy();
const view = document.body.dataset.view;
if (view === "demo") demo().catch(error => { $("#repo-message").textContent = error.message; });
if (view === "runs") runs().catch(error => failure($("#runs-content"), error, runs));
