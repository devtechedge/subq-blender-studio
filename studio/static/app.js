/* SubQ × Blender Studio - front-end logic (vanilla JS, no build step) */
(function () {
  "use strict";

  const IDEAS = [
    "A brass clockwork orrery on an astronomer's desk by candlelight, walnut and glass, warm rim light",
    "A bioluminescent mushroom grove at midnight, glowing spores, wet moss, a winding stone path",
    "A tiny floating island with a lighthouse, waterfalls spilling into the clouds, golden hour",
    "A cyberpunk noodle stall in the rain, neon signs, steam, reflections on wet asphalt",
  ];

  const STAGE_LABELS = {
    queued: "Queued",
    concept: "Designing the scene",
    rendering: "Building and rendering in Blender",
    repairing: "Repairing the script",
    refining: "Art-directing the next pass",
    done: "Render complete",
    failed: "Generation failed",
  };

  const state = {
    config: null,
    jobs: [],
    currentId: null,
    currentRun: null,
    pollTimer: null,
    rounds: 1,
    quality: "hero",
  };

  const $ = (sel) => document.querySelector(sel);

  function esc(value) {
    return String(value === null || value === undefined ? "" : value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function fmtSeconds(sec) {
    sec = Number(sec || 0);
    if (sec < 60) return sec.toFixed(sec < 10 ? 1 : 0) + "s";
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return m + "m " + String(s).padStart(2, "0") + "s";
  }

  function fmtNumber(n) {
    return Number(n || 0).toLocaleString("en-US");
  }

  async function fetchJSON(url, options) {
    const res = await fetch(url, options);
    let body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    if (!res.ok) {
      throw new Error((body && body.error) || ("Request failed: HTTP " + res.status));
    }
    return body;
  }

  function outUrl(runId, relPath) {
    if (!relPath) return "";
    return "/outputs/" + encodeURIComponent(runId) + "/" + relPath.split("/").map(encodeURIComponent).join("/");
  }

  /* ---------------- config + composer ---------------- */

  async function loadConfig() {
    try {
      const cfg = await fetchJSON("/api/config");
      state.config = cfg;
      state.quality = cfg.default_quality || "hero";
      state.rounds = cfg.default_rounds === undefined ? 1 : cfg.default_rounds;
      const chip = $("#engineChip");
      const text = $("#engineChipText");
      if (cfg.has_api_key && cfg.blender) {
        text.textContent = cfg.model + " · " + cfg.effort + " effort · Blender ready";
        chip.classList.remove("bad");
      } else if (!cfg.has_api_key) {
        text.textContent = "SUBQ_API_KEY missing";
        chip.classList.add("bad");
      } else {
        text.textContent = "Blender not found";
        chip.classList.add("bad");
      }
      chip.title = "SubQ key: " + cfg.key_hint + " | Blender: " + (cfg.blender || "not found");
      $("#footVersion").textContent = "v" + cfg.version;
      $("#footOutputs").textContent = cfg.outputs_dir;
      renderQuality();
      renderRounds();
    } catch (err) {
      $("#engineChipText").textContent = "Studio server unreachable";
      $("#engineChip").classList.add("bad");
    }
  }

  function renderIdeas() {
    const box = $("#ideas");
    box.innerHTML = IDEAS.map((idea) => '<button type="button" class="idea" data-idea="' + esc(idea) + '">' + esc(idea.length > 58 ? idea.slice(0, 55) + "…" : idea) + "</button>").join("");
    box.querySelectorAll(".idea").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#prompt").value = btn.getAttribute("data-idea");
        $("#prompt").focus();
        hideError();
      });
    });
  }

  function renderQuality() {
    const group = $("#qualityGroup");
    const presets = (state.config && state.config.quality_presets) || {
      draft: { label: "Draft", width: 960, height: 540 },
      standard: { label: "Standard", width: 1280, height: 720 },
      hero: { label: "Hero", width: 1920, height: 1080 },
    };
    group.innerHTML = Object.keys(presets).map((key) => {
      const p = presets[key];
      const active = key === state.quality ? "active" : "";
      return '<button type="button" class="' + active + '" data-quality="' + esc(key) + '">' + esc(p.label) + "<small>" + esc(p.width + "×" + p.height) + "</small></button>";
    }).join("");
    group.querySelectorAll("button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.quality = btn.getAttribute("data-quality");
        renderQuality();
      });
    });
  }

  function renderRounds() {
    const max = (state.config && state.config.max_rounds) || 4;
    $("#roundsValue").textContent = String(state.rounds);
    $("#roundsMinus").disabled = state.rounds <= 0;
    $("#roundsPlus").disabled = state.rounds >= max;
  }

  function showError(message) {
    const el = $("#formError");
    el.textContent = message;
    el.hidden = false;
  }

  function hideError() {
    const el = $("#formError");
    el.hidden = true;
  }

  function setBusy(busy) {
    const btn = $("#generate");
    btn.disabled = busy;
    $("#btnSpinner").hidden = !busy;
    $("#generateLabel").textContent = busy ? "Generating…" : "Generate 3D scene";
  }

  /* ---------------- generate ---------------- */

  async function submit() {
    hideError();
    const prompt = $("#prompt").value.trim();
    if (!prompt) {
      showError("Write a creative brief first - one sentence is enough.");
      $("#prompt").focus();
      return;
    }
    setBusy(true);
    try {
      const res = await fetchJSON("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: prompt, rounds: state.rounds, quality: state.quality }),
      });
      state.currentId = res.id;
      state.currentRun = res.run;
      renderRun(res.run);
      renderHistory();
      $("#liveCard").scrollIntoView({ behavior: "smooth", block: "start" });
      schedulePoll(res.id, 500);
    } catch (err) {
      setBusy(false);
      showError(err.message || String(err));
    }
  }

  function schedulePoll(id, delay) {
    clearTimeout(state.pollTimer);
    state.pollTimer = setTimeout(() => pollJob(id), delay);
  }

  async function pollJob(id) {
    let run = null;
    try {
      run = await fetchJSON("/api/jobs/" + encodeURIComponent(id));
    } catch (err) {
      if (state.currentId === id) schedulePoll(id, 1500);
      return;
    }
    if (state.currentId !== id) return;
    state.currentRun = run;
    renderRun(run);
    if (run.status === "queued" || run.status === "running") {
      schedulePoll(id, 1000);
    } else {
      setBusy(false);
      loadJobs();
    }
  }

  async function selectJob(id) {
    clearTimeout(state.pollTimer);
    state.currentId = id;
    let run = null;
    try {
      run = await fetchJSON("/api/jobs/" + encodeURIComponent(id));
    } catch (err) {
      return;
    }
    if (state.currentId !== id) return;
    state.currentRun = run;
    const active = run.status === "queued" || run.status === "running";
    setBusy(active);
    renderRun(run);
    renderHistory();
    if (active) schedulePoll(id, 1000);
  }

  /* ---------------- rendering a run ---------------- */

  function stageIndex(stage) {
    if (stage === "queued" || stage === "concept") return 0;
    if (stage === "rendering" || stage === "repairing") return 1;
    if (stage === "refining") return 2;
    if (stage === "done") return 3;
    return -1;
  }

  function renderRun(run) {
    if (!run) return;
    const live = $("#liveCard");
    live.hidden = false;

    const label = STAGE_LABELS[run.stage] || run.stage || "Working";
    $("#liveStage").textContent = label;
    const cfg = run.config || {};
    $("#liveMeta").textContent = [cfg.model, cfg.effort + " effort", cfg.width + "×" + cfg.height, fmtSeconds(run.elapsed_s)].join(" · ");

    const pulse = $("#livePulse");
    pulse.classList.toggle("idle", run.status === "done");
    pulse.classList.toggle("failed", run.status === "failed");

    const idx = stageIndex(run.stage);
    const steps = document.querySelectorAll("#track .track-step");
    steps.forEach((step, i) => {
      step.classList.remove("active", "done");
      if (run.status === "done") {
        step.classList.add("done");
      } else if (i < idx) {
        step.classList.add("done");
      } else if (i === idx) {
        step.classList.add("active");
      }
    });

    $("#briefEcho").textContent = run.prompt || "";

    const events = run.events || [];
    const logEl = $("#log");
    if (!events.length) {
      logEl.innerHTML = '<div class="log-empty">Waiting for the first step…</div>';
    } else {
      logEl.innerHTML = events.slice(-120).map((ev) =>
        '<div class="log-line ' + esc(ev.kind || "info") + '"><span class="t">' + esc(ev.t || "") + '</span><span class="m">' + esc(ev.message || "") + "</span></div>"
      ).join("");
      logEl.scrollTop = logEl.scrollHeight;
    }

    renderResults(run);
    renderHistory();
  }

  function statChips(run, round) {
    const stats = round.stats || {};
    const usage = round.usage || {};
    const chips = [];
    if (stats.engine) chips.push("<b>" + esc(stats.engine === "CYCLES" ? "Cycles" : stats.engine === "BLENDER_EEVEE" ? "EEVEE" : stats.engine) + "</b>");
    if (stats.cycles_samples) chips.push(esc(stats.cycles_samples) + " samples");
    if (stats.eevee_samples) chips.push(esc(stats.eevee_samples) + " samples");
    if (stats.objects !== undefined) chips.push(esc(stats.objects) + " objects");
    if (round.render_s) chips.push(esc(fmtSeconds(round.render_s)) + " render");
    if (usage.completion_tokens) chips.push(fmtNumber(usage.completion_tokens) + " tokens");
    if (usage.reasoning_tokens) chips.push(fmtNumber(usage.reasoning_tokens) + " reasoning");
    return chips.map((c) => '<span class="stat">' + c + "</span>").join("");
  }

  function renderResults(run) {
    const root = $("#results");
    const parts = [];
    const final = run.final;

    if (final && final.render) {
      const stats = final.stats || {};
      const usage = run.usage || {};
      const heroStats = [
        "<b>" + esc(stats.engine === "CYCLES" ? "Cycles" : stats.engine === "BLENDER_EEVEE" ? "EEVEE" : (stats.engine || "render")) + "</b>",
        stats.cycles_samples ? esc(stats.cycles_samples) + " samples" : (stats.eevee_samples ? esc(stats.eevee_samples) + " samples" : ""),
        stats.objects !== undefined ? esc(stats.objects) + " objects" : "",
        final.render_s ? esc(fmtSeconds(final.render_s)) + " render time" : "",
        "<b>" + fmtNumber(usage.completion_tokens) + "</b> output tokens",
        "<b>" + fmtNumber(usage.reasoning_tokens) + "</b> reasoning tokens",
        "<b>" + esc(fmtSeconds(run.elapsed_s)) + "</b> total",
      ].filter(Boolean).map((c) => '<span class="stat">' + c + "</span>").join("");

      const downloads = [
        '<a class="dl primary" href="' + outUrl(run.id, final.render) + '?download=1"><span class="ico">⬇</span>Hero render PNG</a>',
        final.blend ? '<a class="dl" href="' + outUrl(run.id, final.blend) + '?download=1"><span class="ico">◈</span>scene.blend</a>' : "",
        final.glb ? '<a class="dl" href="' + outUrl(run.id, final.glb) + '?download=1"><span class="ico">◈</span>scene.glb</a>' : "",
        final.scene_py ? '<a class="dl" href="' + outUrl(run.id, final.scene_py) + "?download=1" + '"><span class="ico">⌘</span>scene.py</a>' : "",
      ].join("");

      parts.push(
        '<article class="hero-card">' +
          '<div class="hero-media">' +
            '<img src="' + outUrl(run.id, final.render) + '" alt="Final render: ' + esc(run.prompt) + '" />' +
            '<span class="hero-ribbon">Final render · Round ' + esc(final.round) + "</span>" +
          "</div>" +
          '<div class="hero-body">' +
            '<p class="hero-prompt">' + esc(run.prompt) + "</p>" +
            '<div class="hero-stats">' + heroStats + "</div>" +
            '<div class="downloads">' + downloads + "</div>" +
          "</div>" +
        "</article>"
      );
    }

    const rounds = run.rounds || [];
    if (rounds.length) {
      parts.push('<div class="passes-head"><h3>Generation passes</h3><div class="rule"></div></div>');
      parts.push('<div class="passes-grid">' + rounds.map((round) => renderPass(run, round, final)).join("") + "</div>");
    }

    if (run.status === "failed" && run.error) {
      parts.push('<div class="card"><div class="form-error">' + esc(run.error) + "</div></div>");
    }

    root.innerHTML = parts.join("");
  }

  function renderPass(run, round, final) {
    const id = run.id;
    const isFinal = final && final.round === round.index;
    let media = "";
    if (round.render) {
      media = '<div class="pass-media"><img loading="lazy" src="' + outUrl(id, round.render) + '" alt="Round ' + esc(round.index) + ' render" /></div>';
    } else if (round.status === "running") {
      const stage = run.stage || "";
      let working = "SubQ Savant is designing this pass…";
      if (stage === "rendering") working = "Building the scene and rendering in Blender…";
      if (stage === "repairing") working = "Savant is fixing the script and retrying…";
      if (stage === "refining") working = "Savant is studying the previous render…";
      media = '<div class="pass-media failed" style="color:#9aa5b4">' + esc(working) + "</div>";
    } else if (round.status === "failed") {
      media = '<div class="pass-media failed">No render was produced in this pass.</div>';
    }

    const statusClass = round.status === "ok" ? "ok" : (round.status === "failed" ? "failed" : "running");
    const statusText = round.status === "ok" ? (isFinal ? "FINAL" : "RENDERED") : (round.status === "failed" ? "FAILED" : "WORKING");

    const links = [];
    if (round.render) links.push('<a href="' + outUrl(id, round.render) + '?download=1">PNG</a>');
    if (round.blend) links.push('<a href="' + outUrl(id, round.blend) + '?download=1">.blend</a>');
    if (round.glb) links.push('<a href="' + outUrl(id, round.glb) + '?download=1">.glb</a>');
    if (round.scene_py) links.push('<a href="' + outUrl(id, round.scene_py) + '?download=1">scene.py</a>');
    if (round.log) links.push('<a href="' + outUrl(id, round.log) + '" target="_blank" rel="noopener">log</a>');

    const error = round.error ? '<div class="pass-error">' + esc(String(round.error).slice(-1200)) + "</div>" : "";

    return (
      '<article class="pass ' + (isFinal ? "final" : "") + '">' +
        media +
        '<div class="pass-body">' +
          '<div class="pass-top">' +
            '<span class="pass-title"><span class="num">R' + esc(round.index) + "</span>" + esc(round.title || "") + "</span>" +
            '<span class="pass-status ' + statusClass + '">' + statusText + "</span>" +
          "</div>" +
          '<div class="pass-meta">' + statChips(run, round) + "</div>" +
          error +
          (links.length ? '<div class="pass-links">' + links.join("") + "</div>" : "") +
        "</div>" +
      "</article>"
    );
  }

  /* ---------------- history ---------------- */

  async function loadJobs() {
    try {
      const data = await fetchJSON("/api/jobs");
      state.jobs = data.jobs || [];
      renderHistory();
    } catch (err) {
      /* server not ready yet; keep the page quiet */
    }
  }

  function renderHistory() {
    const list = $("#historyList");
    const jobs = state.jobs || [];
    $("#historyCount").textContent = String(jobs.length);
    $("#historyEmpty").hidden = jobs.length > 0;
    list.innerHTML = jobs.map((job) => {
      const active = job.id === state.currentId ? "active" : "";
      const thumb = job.render
        ? '<div class="thumb"><img loading="lazy" src="' + esc(job.render) + '" alt="" /></div>'
        : '<div class="thumb"><span class="placeholder">◌</span></div>';
      const when = (job.created_at || "").replace("T", " ").slice(0, 16);
      return (
        '<button type="button" class="history-item ' + active + '" data-id="' + esc(job.id) + '">' +
          thumb +
          '<div class="history-info">' +
            '<span class="history-prompt">' + esc(job.prompt) + "</span>" +
            '<span class="history-sub"><span class="status-dot ' + esc(job.status) + '"></span>' + esc(job.status) + " · " + esc(when) + "</span>" +
          "</div>" +
        "</button>"
      );
    }).join("");
    list.querySelectorAll(".history-item").forEach((el) => {
      el.addEventListener("click", () => selectJob(el.getAttribute("data-id")));
    });
  }

  /* ---------------- boot ---------------- */

  async function init() {
    renderIdeas();
    $("#roundsMinus").addEventListener("click", () => { if (state.rounds > 0) { state.rounds -= 1; renderRounds(); } });
    $("#roundsPlus").addEventListener("click", () => {
      const max = (state.config && state.config.max_rounds) || 4;
      if (state.rounds < max) { state.rounds += 1; renderRounds(); }
    });
    $("#generate").addEventListener("click", submit);
    $("#prompt").addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") submit();
    });
    $("#prompt").addEventListener("input", hideError);

    await loadConfig();
    await loadJobs();
    const latest = state.jobs[0];
    if (latest) {
      selectJob(latest.id);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
