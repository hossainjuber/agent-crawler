const form = document.querySelector("#search-form");
const button = document.querySelector("#submit-button");
const status = document.querySelector("#status");
const results = document.querySelector("#results");
const historyList = document.querySelector("#history-list");

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function formatScore(value) {
  return value == null ? "N/A" : `${Number(value).toFixed(2)}/5`;
}

function renderEvidence(item) {
  const date = item.observed_at ? new Date(item.observed_at).toLocaleDateString() : "date unavailable";
  return `<div class="evidence"><strong>${escapeHtml(item.claim)}</strong>
    <blockquote>${escapeHtml(item.excerpt)}</blockquote>
    <a href="${escapeHtml(item.source_url)}" target="_blank" rel="noopener noreferrer">Source ↗</a>
    <span> · checked ${escapeHtml(date)} · confidence ${Math.round(item.confidence * 100)}%</span></div>`;
}

function renderCandidate(candidate, index) {
  const criteria = candidate.criteria.map((criterion) => `
    <div class="criterion">
      <span class="criterion-label">${escapeHtml(criterion.label)} · ${Number(criterion.weight).toFixed(0)}% weight · ${Math.round(criterion.evidence_coverage * 100)}% evidence</span>
      <span class="criterion-score">${formatScore(criterion.score)}</span>
      <details>
        <summary>Evidence & method (${criterion.evidence.length})</summary>
        <div class="evidence">${escapeHtml(criterion.rationale)}</div>
        ${criterion.evidence.map(renderEvidence).join("") || '<div class="evidence">No usable evidence.</div>'}
      </details>
    </div>`).join("");
  const meta = [
    candidate.language,
    candidate.license || "License unknown",
    `${Number(candidate.stars).toLocaleString()} stars`,
    candidate.last_updated ? `Updated ${new Date(candidate.last_updated).toLocaleDateString()}` : null,
  ].filter(Boolean).map((tag) => `<span class="pill">${escapeHtml(tag)}</span>`).join("");
  const limitations = candidate.limitations.map(escapeHtml).join(" ");
  return `<article class="candidate">
    <div class="candidate-main">
      <div>
        <h3><span class="pill">#${index + 1}</span> <a href="${escapeHtml(candidate.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(candidate.name)} ↗</a></h3>
        <p>${escapeHtml(candidate.description || "No project description provided.")}</p>
        <div class="meta">${meta}</div>
      </div>
      <div class="score"><strong>${formatScore(candidate.score)}</strong><span>weighted score</span><div class="coverage">${Math.round(candidate.evidence_coverage * 100)}% evidence coverage</div><div class="coverage">${Math.round(candidate.confidence * 100)}% confidence</div></div>
    </div>
    <div class="criteria">${criteria}</div>
    <div class="candidate-limits">${limitations}</div>
  </article>`;
}

function renderReport(payload) {
  const candidates = payload.candidates || [];
  const log = payload.stage_log.map(escapeHtml).join(" · ");
  results.innerHTML = `<div class="report-head"><div><h2>${candidates.length} projects evaluated</h2><p>Rubric ${escapeHtml(payload.rubric_version)} · ${new Date(payload.generated_at).toLocaleString()}</p></div><button id="export-button" type="button">Export JSON ↓</button></div>
    <p class="report-limits">${log}</p>
    <details class="report-limits"><summary>Search queries</summary><ul>${payload.search_queries.map((query) => `<li>${escapeHtml(query)}</li>`).join("")}</ul></details>
    ${candidates.length ? candidates.map(renderCandidate).join("") : '<div class="empty">No public GitHub projects matched. Try a broader description or remove a filter.</div>'}
    <details class="report-limits"><summary>Report limitations</summary><ul>${payload.limitations.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></details>`;
  document.querySelector("#export-button").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "agent-crawler-report.json";
    link.click();
    URL.revokeObjectURL(link.href);
  });
}

async function loadHistory() {
  try {
    const response = await fetch("/api/reports?limit=10");
    if (!response.ok) throw new Error(`Could not load saved reports (${response.status}).`);
    const reports = await response.json();
    historyList.innerHTML = reports.length
      ? reports.map((report) => `<button class="history-item" type="button" data-report-id="${escapeHtml(report.run_id)}">
          <span>${escapeHtml(report.query)}<br><small>${escapeHtml(report.candidate_count)} projects · ${new Date(report.generated_at).toLocaleString()}</small></span><span>Open →</span>
        </button>`).join("")
      : '<span class="hint">Saved reports will show up here after a search.</span>';
  } catch (error) {
    historyList.textContent = error instanceof Error ? error.message : "Could not load saved reports.";
  }
}

historyList.addEventListener("click", async (event) => {
  const target = event.target.closest("[data-report-id]");
  if (!target) return;
  status.classList.remove("error");
  status.textContent = "Loading saved report…";
  try {
    const response = await fetch(`/api/reports/${encodeURIComponent(target.dataset.reportId)}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || `Request failed (${response.status}).`);
    renderReport(payload);
    status.textContent = "Saved report loaded.";
    results.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    status.classList.add("error");
    status.textContent = error instanceof Error ? error.message : "Could not load saved report.";
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(form);
  const weights = Object.fromEntries(
    ["capability", "maturity", "developer_experience", "cost_and_licensing"]
      .map((key) => [key, Number(data.get(key))]),
  );
  const body = {
    query: data.get("query"),
    language: data.get("language") || null,
    license: data.get("license") || null,
    max_results: Number(data.get("max_results")),
    include_archived: data.has("include_archived"),
    weights,
  };
  button.disabled = true;
  status.classList.remove("error");
  status.textContent = "Searching GitHub, checking project documentation, and scoring evidence…";
  results.replaceChildren();
  try {
    const response = await fetch("/api/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || `Request failed (${response.status}).`);
    renderReport(payload);
    await loadHistory();
    status.textContent = "Research complete. Expand each criterion to inspect its evidence.";
  } catch (error) {
    status.classList.add("error");
    status.textContent = error instanceof Error ? error.message : "Research failed unexpectedly.";
  } finally {
    button.disabled = false;
  }
});
