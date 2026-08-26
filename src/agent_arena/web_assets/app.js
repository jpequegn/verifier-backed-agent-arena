const byId = (id) => document.getElementById(id);
const formatNumber = (value) => value === null || value === undefined ? "-" : Number(value).toLocaleString();
const percent = (value) => `${(Number(value || 0) * 100).toFixed(0)}%`;
const shortId = (value) => value ? `${value.slice(0, 10)}...` : "-";
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"]/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;"
})[char]);

function metric(label, value) {
  return `<div class="metric"><span class="metric-label">${escapeHtml(label)}</span><strong class="metric-value">${escapeHtml(value)}</strong></div>`;
}

function renderOverview(state) {
  const m = state.metrics;
  byId("metrics").innerHTML = [
    metric("Best verified score", formatNumber(m.best_score)),
    metric("Valid submissions", percent(m.valid_submission_rate)),
    metric("Tokens / improvement", formatNumber(m.tokens_per_improvement)),
    metric("Borrowing rate", percent(m.borrowing_rate)),
    metric("Diversity", percent(m.diversity_rate)),
    metric("Time to best", m.time_to_best_round ? `Round ${m.time_to_best_round}` : "-")
  ].join("");
  byId("round-count").textContent = `${state.run.rounds_completed} rounds complete`;
  byId("rounds").innerHTML = state.rounds.map((round) => `
    <div class="round"><strong>Round ${round.round_number}</strong><span>${formatNumber(round.best_score)}</span><small>${round.submissions} submissions</small></div>
  `).join("");
  byId("agents").innerHTML = state.agents.map((agent) => {
    const tokenShare = agent.token_budget ? Math.min(100, agent.tokens_used / agent.token_budget * 100) : 0;
    return `<div class="agent">
      <div class="agent-line"><strong>${escapeHtml(agent.agent_id)}</strong><span>${agent.tokens_used} / ${agent.token_budget} tokens</span></div>
      <div class="budget" aria-label="${escapeHtml(agent.agent_id)} token budget"><span style="width:${tokenShare}%"></span></div>
      <div class="agent-line muted"><span>${agent.submissions} submissions</span><span>${agent.actions_used} / ${agent.action_budget} actions</span></div>
    </div>`;
  }).join("");
}

function showSolution(solution) {
  const attribution = solution.attribution || {};
  byId("solution-detail").innerHTML = `<div class="detail-grid">
    <div><strong>${escapeHtml(solution.agent_id)}</strong><br><code>${escapeHtml(solution.solution_id)}</code></div>
    <div><strong>Rationale</strong><br>${escapeHtml(solution.rationale)}<br><span class="muted">Parent: ${escapeHtml(attribution.parent_solution_id || "none")}</span></div>
  </div>`;
}

function renderSolutions(state) {
  byId("solution-count").textContent = `${state.solutions.length} verified submissions`;
  byId("solution-rows").innerHTML = state.solutions.map((solution, index) => `
    <tr data-solution="${index}" tabindex="0">
      <td class="rank">${solution.rank ?? "-"}</td><td>${escapeHtml(solution.agent_id)}</td><td>${solution.round_number}</td>
      <td>${formatNumber(solution.scalar_score)}</td><td>${formatNumber(solution.makespan)}</td><td>${formatNumber(solution.idle_time)}</td><td>${formatNumber(solution.load_spread)}</td>
      <td><span class="tag ${escapeHtml(solution.attribution?.kind || "original")}">${escapeHtml(solution.attribution?.kind || "original")}</span></td>
    </tr>`).join("");
  document.querySelectorAll("[data-solution]").forEach((row) => {
    const select = () => showSolution(state.solutions[Number(row.dataset.solution)]);
    row.addEventListener("click", select);
    row.addEventListener("keydown", (event) => { if (event.key === "Enter") select(); });
  });
  if (state.solutions.length) showSolution(state.solutions[0]);
}

function renderTraces(state) {
  byId("traces").innerHTML = state.traces.map((item) => `
    <article class="trace-item">
      <div class="trace-head"><div><strong>${escapeHtml(item.agent_id)}</strong> <span class="muted">round ${item.round_number} / ${shortId(item.solution_id)}</span></div><span class="tag ${item.valid ? "" : "invalid"}">${item.valid ? "valid" : "rejected"}</span></div>
      <div class="trace-checks">${item.trace.map((check) => `<span class="trace-check ${check.status === "failed" ? "failed" : ""}">${escapeHtml(check.check)}: ${escapeHtml(check.status)}</span>`).join("")}</div>
    </article>`).join("");
}

function renderCollaboration(state) {
  byId("collaboration-count").textContent = `${state.collaboration.length} attributable submissions`;
  byId("collaboration-list").innerHTML = state.collaboration.length ? state.collaboration.map((item) => {
    const attribution = item.attribution || {};
    return `<article class="collaboration-item"><div class="collaboration-head"><strong>${escapeHtml(item.agent_id)} / round ${item.round_number}</strong><span class="tag">${escapeHtml(attribution.kind || "cited")}</span></div><p class="citation">Parent agent: ${escapeHtml(attribution.parent_agent_id || "none")} | Parent solution: ${escapeHtml(attribution.parent_solution_id || "none")} | Citations: ${escapeHtml(item.citations.join(", ") || "none")}</p></article>`;
  }).join("") : '<div class="empty">No cross-solution citations in this run.</div>';
}

function renderExperiments(state) {
  byId("shared-lift").textContent = state.shared_lift_over_isolated === null ? "No comparison report" : `Shared lift: ${formatNumber(state.shared_lift_over_isolated)}`;
  byId("experiment-rows").innerHTML = state.experiments.map((item) => `
    <tr><td><strong>${escapeHtml(item.variant)}</strong></td><td>${formatNumber(item.best_score.mean)}</td><td>${formatNumber(item.best_score.lower)} to ${formatNumber(item.best_score.upper)}</td><td>${percent(item.valid_submission_rate_mean)}</td><td>${formatNumber(item.tokens_per_improvement_mean)}</td><td>${percent(item.borrowing_rate_mean)}</td><td>${percent(item.diversity_rate_mean)}</td></tr>
  `).join("");
  byId("ablations").innerHTML = state.ablations.map((item) => `<div class="ablation"><strong>${escapeHtml(item.variant)}</strong><span class="muted"> Score delta from shared: ${formatNumber(item.best_score_delta_from_shared)} | Valid-rate delta: ${percent(item.valid_rate_delta_from_shared)}</span></div>`).join("");
}

async function loadState() {
  byId("health").textContent = "Loading";
  byId("error").hidden = true;
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error(`API returned ${response.status}`);
    const state = await response.json();
    byId("health").textContent = "Verified artifact";
    byId("run-id").textContent = shortId(state.run.run_id);
    byId("run-id").title = state.run.run_id;
    byId("result-id").textContent = `Result ${shortId(state.run.result_id)}`;
    renderOverview(state);
    renderSolutions(state);
    renderTraces(state);
    renderCollaboration(state);
    renderExperiments(state);
    document.body.dataset.state = "ready";
  } catch (error) {
    byId("health").textContent = "Unavailable";
    byId("error").textContent = error.message;
    byId("error").hidden = false;
    document.body.dataset.state = "error";
  }
}

document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((item) => item.classList.toggle("active", item === tab));
  document.querySelectorAll(".panel").forEach((panel) => panel.classList.toggle("active", panel.id === tab.dataset.target));
}));
byId("refresh").addEventListener("click", loadState);
loadState();
