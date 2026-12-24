"use strict";
const $ = (s) => document.querySelector(s);
let session = sessionStorage.getItem("threadline-session") || crypto.randomUUID();
sessionStorage.setItem("threadline-session", session);
let currentRun = null;
let busy = false;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { "Content-Type": "application/json" } });
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the form fields and try again.");
  return data;
}

function notice(message, error = false) {
  $("#notice").textContent = message;
  $("#notice").classList.toggle("error", error);
  $("#notice").hidden = false;
}

async function view(name) {
  document.querySelectorAll(".view").forEach(n => n.hidden = n.id !== `${name}-view`);
  document.querySelectorAll(".nav").forEach(n => n.classList.toggle("active", n.dataset.view === name));
  $("#view-title").textContent = { briefing: "Briefing", memory: "Saved notes", history: "Run history" }[name];
  if (name === "memory") await loadMemories();
  if (name === "history") await loadHistory();
}

function showEvidence(key, quote) {
  const target = document.getElementById(`source-${key}`);
  if (!target) return;
  target.open = true;
  const block = target.querySelector("blockquote");
  block.textContent = quote;
  block.hidden = false;
  target.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "center" });
}

function renderRun(run) {
  currentRun = run;
  $("#empty-state").hidden = true;
  $("#result").hidden = false;
  $("#result-title").textContent = run.status === "error" ? "Run failed" : "Results";
  $("#run-stats").replaceChildren();
  const stats = [[run.evidence.length, "sources read"], [run.claims.length, "cited findings"],
    [run.tool_calls || 0, "tool calls"], [(run.duration_ms / 1000).toFixed(1) + "s", "elapsed"]];
  if (run.usage.calls) stats.push([run.usage.input_tokens + run.usage.output_tokens, "model tokens"]);
  stats.forEach(([value, label]) => {
    const stat = el("div", undefined, "stat");
    stat.append(el("b", String(value)), document.createTextNode(label));
    $("#run-stats").append(stat);
  });
  $("#answer").replaceChildren();
  for (const [kind, title] of [["risk", "Current risks"], ["change", "What changed"], ["context", "Project context"]]) {
    const claims = run.claims.filter(c => c.kind === kind);
    if (!claims.length) continue;
    const group = el("section", undefined, `finding-group ${kind}`);
    group.append(el("h3", title));
    claims.forEach(claim => {
      const card = el("article", undefined, "claim");
      card.append(el("p", claim.text));
      claim.citations.forEach(c => {
        const button = el("button", c.key, "citation");
        button.title = `Inspect evidence from ${c.key}`;
        button.onclick = () => showEvidence(c.key, c.quote);
        card.append(button);
      });
      group.append(card);
    });
    $("#answer").append(group);
  }
  $("#gaps").replaceChildren(el("h3", "Limits & missing evidence"));
  $("#gaps").hidden = !run.gaps.length;
  const list = el("ul");
  run.gaps.forEach(gap => list.append(el("li", gap)));
  $("#gaps").append(list);
  $("#evidence").replaceChildren();
  $("#evidence-count").textContent = String(run.evidence.length).padStart(2, "0");
  run.evidence.forEach(source => {
    const detail = el("details", undefined, "source");
    detail.id = `source-${source.key}`;
    detail.append(el("summary", `${source.key} · ${source.title}`));
    const quote = el("blockquote"); quote.hidden = true;
    detail.append(quote, el("p", `Source updated ${new Date(source.updated).toLocaleString()}`, "small muted"), el("pre", source.text));
    const url = new URL(source.url, location.origin);
    if (["http:", "https:"].includes(url.protocol)) {
      const link = el("a", "Open source");
      link.href = url.href; link.target = "_blank"; link.rel = "noopener noreferrer";
      detail.append(link);
    }
    $("#evidence").append(detail);
  });
  $("#trace").replaceChildren();
  run.events.forEach((event, index) => {
    const row = el("details", undefined, `trace-event ${event.status}`);
    row.append(el("summary", `${String(index + 1).padStart(2, "0")} ${event.name}`));
    row.append(el("time", `${event.duration_ms} ms · ${event.status}`));
    row.append(el("pre", JSON.stringify({ input: event.input, output: event.output }, null, 2)));
    $("#trace").append(row);
  });
  $("#memory-used").textContent = run.memory_used.length ? `Memory recalled: ${run.memory_used.map(m => m.key).join(", ")}.` : "No saved memory was used in this run.";
}

$("#question-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  if ($("#since").value > $("#until").value) return notice("Start date must be on or before end date.", true);
  busy = true;
  $("#notice").hidden = true;
  $("#run-button").disabled = true;
  $("#loading").hidden = false;
  $("#empty-state").hidden = true;
  $("#result").hidden = true;
  const start = Date.now();
  $("#elapsed").textContent = "0s";
  const timer = setInterval(() => $("#elapsed").textContent = `${Math.floor((Date.now() - start) / 1000)}s`, 1000);
  try {
    const run = await api("/api/ask", { method: "POST", body: JSON.stringify({ question: $("#question").value, session_id: session, since: $("#since").value, until: $("#until").value }) });
    renderRun(run);
  } catch (error) { notice(error.message, true); $("#empty-state").hidden = false; }
  finally { busy = false; clearInterval(timer); $("#loading").hidden = true; $("#run-button").disabled = false; }
});

async function loadMemories() {
  const notes = await api(`/api/memories?session_id=${encodeURIComponent(session)}`);
  $("#memory-count").textContent = String(notes.length);
  $("#memories").replaceChildren();
  if (!notes.length) $("#memories").append(el("p", "No saved notes.", "muted small"));
  notes.forEach(note => {
    const card = el("article", undefined, "note");
    card.append(el("h3", note.key), el("p", note.text));
    const meta = el("div", undefined, "note-meta");
    meta.append(el("span", `${note.kind.replaceAll("_", " ")} · expires ${new Date(note.expires * 1000).toLocaleDateString()}`));
    const remove = el("button", "Forget");
    remove.onclick = async () => {
      try { await api(`/api/memories/${note.id}`, { method: "DELETE" }); await loadMemories(); }
      catch (error) { notice(error.message, true); }
    };
    meta.append(remove); card.append(meta); $("#memories").append(card);
  });
}

$("#memory-form").onsubmit = async event => {
  event.preventDefault();
  try {
    await api("/api/memories", { method: "POST", body: JSON.stringify({ key: $("#memory-key").value, text: $("#memory-text").value, kind: $("#memory-kind").value, lifetime: $("#memory-lifetime").value, session_id: session }) });
    $("#memory-form").reset(); await loadMemories(); notice("Note saved. It can be recalled in the next briefing.");
  } catch (error) { notice(error.message, true); }
};

$("#new-session").onclick = async () => {
  session = crypto.randomUUID(); sessionStorage.setItem("threadline-session", session);
  try { await loadMemories(); notice("New session started. Long-term notes remain available."); }
  catch (error) { notice(error.message, true); }
};

async function loadHistory() {
  const runs = await api("/api/runs");
  $("#history-list").replaceChildren();
  if (!runs.length) $("#history-list").append(el("p", "No briefings yet. Your first run will appear here.", "muted"));
  runs.forEach(run => {
    const row = el("button", undefined, "history-item");
    const text = el("div");
    text.append(el("strong", run.question), el("small", `${new Date(run.started_at).toLocaleString()} · ${run.status} · ${(run.duration_ms / 1000).toFixed(1)}s`));
    row.append(text, el("span", "Open"));
    row.onclick = async () => {
      try { const full = await api(`/api/runs/${run.id}`); await view("briefing"); renderRun(full); }
      catch (error) { notice(error.message, true); }
    };
    $("#history-list").append(row);
  });
}

$("#clear-runs").onclick = async () => {
  if (!confirm("Delete saved runs and recent question context? Saved memory notes will stay.")) return;
  try { await api("/api/runs", { method: "DELETE" }); currentRun = null; $("#result").hidden = true; $("#empty-state").hidden = false; await loadHistory(); notice("Run history cleared."); }
  catch (error) { notice(error.message, true); }
};

$("#export-button").onclick = () => {
  if (!currentRun) return;
  const link = el("a");
  const url = URL.createObjectURL(new Blob([JSON.stringify(currentRun, null, 2)], { type: "application/json" }));
  link.href = url; link.download = `threadline-${currentRun.id}.json`; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

document.querySelectorAll(".nav").forEach(button => button.onclick = () => view(button.dataset.view).catch(e => notice(e.message, true)));
(async () => {
  const config = await api("/api/config");
  $("#project-name").textContent = config.project;
  
  $("#mode-label").textContent = config.model_mode === "llm" ? `Model: ${config.model}` : "Live data · extractive mode";
  $("#source-status").textContent = config.source === "github" ? "GitHub source configured" : "Jira source configured";
  $("#source-caption").textContent = `${config.source === "github" ? "Live GitHub" : "Live Jira"} · read through MCP`;
  $("#since").value = config.since; $("#until").value = config.until;
  await loadMemories();
})().catch(error => notice(error.message, true));
