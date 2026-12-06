"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const NAV_GROUPS = [
  { title: "CREATE", items: [
    ["overview", "Overview"], ["task-factory", "Task Factory"], ["image-studio", "Image Studio"],
    ["chart-builder", "Chart Builder"], ["dataset-library", "Dataset Library"],
    ["question-builder", "Question Builder"], ["verification", "Verification Studio"],
  ]},
  { title: "EVALUATE & REVIEW", items: [
    ["playground", "Playground"], ["benchmark", "Benchmark Studio"], ["comparison", "Model Comparison"],
    ["failures", "Failure Analysis"], ["history", "Test History"],
  ]},
  { title: "EXPERIMENTS", items: [["stress", "Visual Stress Lab"], ["human-vs-ai", "Human vs AI"]] },
  { title: "WORKSPACE", items: [["settings", "Settings"], ["docs", "Documentation"]] },
];
const ROUTES = NAV_GROUPS.flatMap(g => g.items);

const S = {
  sel: +localStorage.getItem("vb.sel") || null,
  run: +localStorage.getItem("vb.run") || null,
  dataset: localStorage.getItem("vb.dataset") || "",
  playModel: localStorage.getItem("vb.playModel") || "",
  status: null,
  cfg: null,
  timer: null,
  navId: 0,
};
const pct = v => (v == null ? "–" : (Number((v * 100).toFixed(1))) + "%");
const wrapTable = html => `<div class="table-wrap">${html}</div>`;
function runModeBadge(r) {
  if (r.mixed) return '<span class="pill live">Live</span> <span class="pill sim">Simulated separated</span>';
  return r.simulated ? '<span class="pill sim">Simulated · excluded from live</span>' : '<span class="pill live">Live</span>';
}
const readyLiveModels = () => (S.status && S.status.models ? S.status.models.filter(m => m.live && m.ready) : []);
function defaultModelId(preferred = "") {
  const models = (S.status && S.status.models) || [];
  if (preferred && models.some(m => m.id === preferred && (!m.live || m.ready))) return preferred;
  const readyLive = readyLiveModels();
  if (S.cfg && S.cfg.run_mode === "live" && readyLive.length) {
    const gem = readyLive.find(m => m.id === "gemini");
    return (gem || readyLive[0]).id;
  }
  return models[0] ? models[0].id : "atlas";
}
function modelOptionText(x) {
  if (!x.live) return x.label;
  return x.ready ? `${x.label} · ${x.model}` : `${x.label} – not connected`;
}

async function api(path, body, method) {
  const opt = body !== undefined ? { method: method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  let r;
  try { r = await fetch("/api/" + path, opt); } catch { throw new Error("Cannot reach the VisionBench server. Is it running?"); }
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Request failed");
  return j;
}

function toast(m) {
  const t = $("#toast");
  t.textContent = m;
  t.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.remove("show"), 3500);
}
const fail = e => toast(e.message || String(e));
function msg(kind, text) { return `<div class="msg ${kind}" role="${kind === "err" ? "alert" : "status"}">${esc(text)}</div>`; }
function select(id) { S.sel = id; localStorage.setItem("vb.sel", id); }
function imgBox(id, extra = "") {
  return `<div class="canvasbox"><img ${extra} src="/api/items/${id}/image?t=${Date.now()}" alt="Visual for item ${id}"></div>`;
}
function badge(it) {
  const s = it.status || "draft";
  const cls = s === "verified" ? "ok" : s === "flagged" ? "bad" : "";
  return `<span class="pill ${cls}">${esc(s.replace("_", " "))}</span>${it.simulated ? ' <span class="pill sim">Simulated</span>' : ""}`;
}
async function selectedItem() {
  if (!S.sel) return null;
  try { return await api("items/" + S.sel); } catch { return null; }
}
function needSel() {
  return `<div class="empty">No visual selected yet.<br><br><a class="btn" href="#dataset-library">Choose in Dataset Library</a> <a class="btn sec" href="#chart-builder">Build a chart</a></div>`;
}
function b64file(file) {
  return new Promise((res, rej) => {
    const f = new FileReader();
    f.onload = () => res(String(f.result).split(",")[1]);
    f.onerror = rej;
    f.readAsDataURL(file);
  });
}

function renderChrome(routeName, title, subtitle, ctaHtml = "") {
  const readyLive = readyLiveModels();
  const badgeText = readyLive.length
    ? "Live: " + readyLive.map(m => `${m.id === "gemini" ? "Gemini" : m.id === "openai" ? "OpenAI" : m.label} (${m.model})`).join(" · ")
    : "Simulated mode";
  const wsBadge = `<a class="ws-badge${readyLive.length ? " live" : ""}" href="#settings" title="${readyLive.length ? "Manage live provider settings" : "Configure live API keys in Settings"}">${esc(badgeText)}</a>`;
  return `
    <div class="topbar">
      <div class="crumb"><strong>VisionBench workspace</strong><span>/</span><span>${esc(routeName)}</span></div>
      <div class="top-actions">${wsBadge}<a class="help-pill" href="#docs">Help</a><span class="avatar" aria-hidden="true">V</span></div>
    </div>
    <div class="page-head">
      <div><h1>${esc(title)}</h1><p class="sub">${esc(subtitle)}</p></div>
      ${ctaHtml ? `<div>${ctaHtml}</div>` : ""}
    </div>`;
}

// ---------------------------------------------------------------- navigation
let navIdx = 0;
$("#nav").innerHTML = NAV_GROUPS.map(g =>
  `<div class="nav-sec">${esc(g.title)}</div>` +
  g.items.map(([k, n]) => {
    navIdx += 1;
    return `<a href="#${k}" data-k="${k}"><span class="n">${String(navIdx).padStart(2, "0")}</span><span class="lbl">${esc(n)}</span><span class="dot" aria-hidden="true"></span></a>`;
  }).join("")
).join("");

function closeDrawer() {
  $("#side").classList.remove("open");
  $("#backdrop").hidden = true;
  $("#navtoggle").setAttribute("aria-expanded", "false");
}
$("#navtoggle").onclick = () => {
  const open = $("#side").classList.toggle("open");
  $("#backdrop").hidden = !open;
  $("#navtoggle").setAttribute("aria-expanded", String(open));
};
$("#backdrop").onclick = closeDrawer;

async function go() {
  clearInterval(S.timer);
  const myNav = ++S.navId;
  const k = (location.hash || "#overview").slice(1).split("?")[0];
  const r = ROUTES.find(x => x[0] === k) || ROUTES[0];
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.k === r[0]));
  closeDrawer();
  const m = $("#main");
  m.innerHTML = `<p class="muted"><span class="spinner"></span> Loading…</p>`;
  document.title = r[1] + " · VisionBench";
  try {
    const [st, cfg] = await Promise.all([api("status"), api("settings").catch(() => null)]);
    if (S.navId !== myNav) return;
    S.status = st;
    S.cfg = cfg;
    await PAGES[r[0]](m);
  } catch (e) {
    if (S.navId === myNav) m.innerHTML = renderChrome(r[1], r[1], "") + msg("err", e.message);
  }
  if (S.navId === myNav) m.focus({ preventScroll: true });
}
window.addEventListener("hashchange", go);

// ---------------------------------------------------------------- 01 Overview
const PAGES = {};
PAGES.overview = async m => {
  const [items, runs, ds] = await Promise.all([api("items"), api("runs"), api("datasets")]);
  const liveRuns = runs.filter(r => !r.simulated);
  const simRuns = runs.filter(r => r.simulated);
  const readyLive = readyLiveModels();
  const gemini = (S.status.models || []).find(x => x.id === "gemini");
  const initialMode = liveRuns.length ? "live" : "sim";
  const latestLive = liveRuns[0] ? await api("runs/" + liveRuns[0].id).catch(() => null) : null;
  const latestSim = simRuns[0] ? await api("runs/" + simRuns[0].id).catch(() => null) : null;

  const activeDs = ds.find(d => d.dataset === S.dataset && d.n > 0) || ds.find(d => d.n > 0) || ds[0] || null;
  const dsItems = activeDs ? items.filter(i => i.dataset === activeDs.dataset) : items;
  const dsChartItem = dsItems.find(i => i.kind === "chart") || dsItems[0] || items[0] || null;

  const renderRunCard = (mode) => {
    const run = mode === "live" ? latestLive : latestSim;
    if (!run) {
      return mode === "live"
        ? `<div class="empty">No live benchmark runs yet.${gemini && gemini.ready ? " Gemini is connected and ready." : " Connect a live provider in Settings or run an offline simulation."}<br><br><a class="btn sec" href="#benchmark">Run live benchmark</a> <a class="btn sec" href="#playground">Try Playground</a></div>`
        : `<div class="empty">No simulated runs yet. Run Atlas/Nova in Benchmark Studio to test offline.<br><br><a class="btn sec" href="#benchmark">Open Benchmark Studio</a></div>`;
    }
    return `
      <div class="row between" style="margin-bottom:14px">
        <span class="muted">${esc(run.label)} &nbsp;/&nbsp; ${run.snapshot.length} verified questions · ${esc(run.status)}</span>
        <span>${runModeBadge(run)}</span>
      </div>
      ${run.models.map((mm, idx) => {
        const s = (run.summaries && run.summaries[mm]) || { correct: 0, completed: 0, accuracy: null };
        const w = s.accuracy == null ? 0 : Math.round(s.accuracy * 100);
        const mPill = s.simulated ? '<span class="pill sim">sim</span>' : '<span class="pill live">live</span>';
        return `<div class="bar-row"><div class="name">${esc(mm)} ${mPill}</div><div class="bar"><i class="${idx % 2 ? "purple" : ""}" style="width:${w}%"></i></div><div class="val">${s.correct} / ${s.completed} &nbsp; ${s.accuracy == null ? "no score" : pct(s.accuracy)}</div></div>`;
      }).join("")}
      <p class="muted" style="font-size:13px;margin-top:12px">Live runs: ${liveRuns.length} · Simulated runs: ${simRuns.length} (strictly separated from live metrics)</p>
      <div class="divider"></div>
      <div class="row">
        <a class="btn sec" href="#comparison">Compare models</a>
        <a class="btn sec" href="#failures">Inspect errors</a>
        <a class="btn sec" href="#history">All runs (${runs.length})</a>
      </div>`;
  };

  m.innerHTML = renderChrome(
    "Overview",
    "Overview",
    "Start with a visual, check the answer, then test a model.",
    `<a class="btn" href="#benchmark">New benchmark &nbsp;+</a>`
  ) + `
  <div class="grid g3">
    <div class="card grad-blue action-card">
      <div><h2>Generate a scene</h2><p>Shapes, colours and positions</p></div>
      <div><a class="btn white" href="#task-factory">Task Factory &nbsp;→</a></div>
    </div>
    <div class="card grad-peach action-card">
      <div><h2>Upload an image</h2><p>Photos, screenshots and graphs</p></div>
      <div><a class="btn white" href="#image-studio">Image Studio &nbsp;→</a></div>
    </div>
    <div class="card grad-mint action-card">
      <div><h2>Build a chart</h2><p>CSV data or generated values</p></div>
      <div><a class="btn white" href="#chart-builder">Chart Builder &nbsp;→</a></div>
    </div>
  </div>
  <div class="card tight" style="margin-top:20px">
    <div class="row between">
      <div class="row">
        <span class="pill ${readyLive.length ? "ok" : "sim"}">${readyLive.length ? "Live Connected" : "Offline Simulation"}</span>
        <span>${gemini && gemini.ready ? `Google Gemini ready (<b>${esc(gemini.model)}</b>)` : "No live API key active; Atlas & Nova offline simulators ready."}</span>
      </div>
      <div class="row">
        <a class="btn sec sm" href="#playground">Playground</a>
        <a class="btn sec sm" href="#benchmark">Benchmark Studio</a>
        <a class="btn sec sm" href="#settings">Settings</a>
      </div>
    </div>
  </div>
  <div class="grid g-ov-bot" style="margin-top:20px">
    <div class="card">
      <div class="row between" style="margin-bottom:14px">
        <h2 style="margin:0">Latest benchmark</h2>
        <div class="row" style="gap:6px">
          <button type="button" class="tab-pill ${initialMode === "live" ? "on" : ""}" id="ov-tab-live">Live (${liveRuns.length})</button>
          <button type="button" class="tab-pill ${initialMode === "sim" ? "on" : ""}" id="ov-tab-sim">Simulated (${simRuns.length})</button>
        </div>
      </div>
      <div id="ov-run-body">${renderRunCard(initialMode)}</div>
    </div>
    <div class="card">
      <h2>${activeDs ? esc(activeDs.dataset) : "Active dataset"}</h2>
      ${dsChartItem ? imgBox(dsChartItem.id, 'style="max-height:175px"') : `<div class="empty" style="margin:12px 0">No visuals created yet.</div>`}
      <p style="margin:16px 0">${activeDs ? `${activeDs.visuals} visuals &nbsp;/&nbsp; ${activeDs.verified} verified questions (${activeDs.n} total)` : "Import the acceptance set or create a visual above."}</p>
      <div class="row">
        <a class="btn sec" href="#dataset-library">Browse datasets</a>
        ${!ds.some(d => d.dataset === "Visual basics") ? `<button class="btn sec" id="ov-imp">Load Visual basics</button>` : ""}
      </div>
    </div>
  </div>`;
  $("#ov-tab-live").onclick = () => {
    $("#ov-tab-live").classList.add("on");
    $("#ov-tab-sim").classList.remove("on");
    $("#ov-run-body").innerHTML = renderRunCard("live");
  };
  $("#ov-tab-sim").onclick = () => {
    $("#ov-tab-sim").classList.add("on");
    $("#ov-tab-live").classList.remove("on");
    $("#ov-run-body").innerHTML = renderRunCard("sim");
  };
  if ($("#ov-imp")) {
    $("#ov-imp").onclick = async () => {
      try { await api("datasets/import-acceptance", {}); toast("Imported Visual basics (8 verified questions)."); go(); }
      catch (e) { fail(e); }
    };
  }
};

// ---------------------------------------------------------------- 02 Task Factory
PAGES["task-factory"] = async m => {
  const cur = await selectedItem();
  const isScene = cur && cur.kind === "scene" && cur.scene;
  const defDiff = (isScene ? cur.difficulty : (S.cfg && S.cfg.default_difficulty)) || "easy";
  const defSeed = isScene ? cur.scene.seed : "0482";
  const defPal = isScene && Array.isArray(cur.scene.palette) && cur.scene.palette.length ? cur.scene.palette : ["blue", "purple", "orange"];
  m.innerHTML = renderChrome(
    "Task Factory",
    "Task Factory",
    "Generate a repeatable scene and questions with known answers.",
    `<a class="btn" href="#question-builder">Build questions &nbsp;→</a>`
  ) + `
  <div class="grid g-task">
    <div class="card">
      <h2>Scene settings</h2>
      <label for="diff">Difficulty</label>
      <select id="diff">${["easy", "medium", "hard"].map(d => `<option value="${d}" ${defDiff === d ? "selected" : ""}>${d[0].toUpperCase() + d.slice(1)}</option>`).join("")}</select>
      <label for="cnt">Object count (blank = automatic)</label>
      <input id="cnt" type="number" min="2" max="14" placeholder="7">
      <label for="seed">Seed</label>
      <div class="row"><input id="seed" value="${esc(defSeed)}" style="flex:1"><button class="btn sec sm" id="rnd">Random</button></div>
      <div style="margin-top:8px"><button class="btn sec sm" id="p0482">Preset 0482 (3 blue, 2 purple, 2 orange)</button></div>
      <label>Palette</label>
      <div class="row">${["blue", "purple", "orange", "green", "red", "teal"].map(c => `<label class="inline"><input type="checkbox" class="pal" value="${c}" ${defPal.includes(c) ? "checked" : ""}> ${c}</label>`).join("")}</div>
      <label for="which">Question focus</label>
      <select id="which"><option value="0">First available (count)</option><option value="1">Second</option><option value="2">Third</option><option value="3">Fourth (most common / position)</option></select>
      <p class="muted" style="font-size:13px">Same seed + settings + generator version always recreates the same scene.</p>
      <button class="btn sec full" id="gen" style="margin-top:12px">Regenerate</button>
      <div class="divider"></div>
      <h3 style="margin-top:0">Random chart data</h3>
      <div class="row"><select id="rct" style="flex:1"><option value="line">line</option><option value="bar">bar</option><option value="grouped_bar">grouped_bar</option><option value="pie">pie</option><option value="scatter">scatter</option></select><button class="btn sec sm" id="rc">Generate chart</button></div>
    </div>
    <div class="grid">
      <div class="card">
        <div class="row between"><h2>Scene preview</h2><span class="muted" id="sc-meta">${isScene ? "Seed " + esc(cur.scene.seed) + " · " + cur.scene.shapes.length + " objects" : "Ready"}</span></div>
        <div id="sc-prev">${isScene ? imgBox(cur.id) : `<div class="empty">Click Regenerate to render a seeded scene.</div>`}</div>
      </div>
      <div class="card grad-blue">
        <div class="row between" style="align-items:flex-end">
          <div style="flex:1;min-width:220px">
            <div class="muted" style="font-size:14px">Generated question &amp; computed answer</div>
            <h2 id="sc-q" style="margin:6px 0">${isScene ? esc(cur.question) : "How many blue spheres are there?"}</h2>
            <div id="sc-ans">${isScene ? `Answer: <b>${esc(cur.expected)}</b> · ${esc(cur.provenance.rule)} · ${esc(cur.provenance.generator)}` : "Press Regenerate to compute and pixel-verify."}</div>
          </div>
          <div class="row"><a class="btn white" href="#verification">Verify</a><a class="btn white" href="#playground">Test in Playground</a></div>
        </div>
      </div>
    </div>
  </div>`;

  let preset = defSeed === "0482" ? "0482" : null;
  $("#seed").oninput = () => { preset = null; };
  $("#p0482").onclick = () => { $("#seed").value = "0482"; preset = "0482"; $("#cnt").value = ""; $("#gen").click(); };
  $("#rnd").onclick = () => { $("#seed").value = String(Math.floor(Math.random() * 9000) + 1000); preset = null; };
  $("#gen").onclick = async () => {
    const btn = $("#gen");
    btn.disabled = true;
    try {
      const palette = [...document.querySelectorAll(".pal:checked")].map(x => x.value);
      const it = await api("scene", {
        seed: $("#seed").value, difficulty: $("#diff").value, palette,
        preset: preset && $("#seed").value === "0482" ? "0482" : null,
        which: +$("#which").value, count: $("#cnt").value || null,
        dataset: S.dataset || "My dataset",
      });
      select(it.id);
      $("#sc-meta").textContent = `Seed ${it.scene.seed} · ${it.scene.shapes.length} objects`;
      $("#sc-prev").innerHTML = imgBox(it.id);
      $("#sc-q").textContent = it.question;
      $("#sc-ans").innerHTML = `Answer: <b>${esc(it.expected)}</b> · ${esc(it.provenance.rule)} · ${esc(it.provenance.generator)}`;
    } catch (e) { $("#sc-ans").innerHTML = msg("err", e.message); }
    finally { btn.disabled = false; }
  };
  $("#rc").onclick = async () => {
    const btn = $("#rc");
    btn.disabled = true;
    try {
      const it = await api("chart/random", { chart_type: $("#rct").value, dataset: S.dataset || "My dataset" });
      select(it.id);
      $("#sc-meta").textContent = `Random ${it.spec.type} chart`;
      $("#sc-prev").innerHTML = imgBox(it.id);
      $("#sc-q").textContent = it.question;
      $("#sc-ans").innerHTML = `Answer: <b>${esc(it.expected)}</b> · <a href="#verification">Verify in Studio</a>`;
    } catch (e) { fail(e); }
    finally { btn.disabled = false; }
  };
};

// ---------------------------------------------------------------- 03 Image Studio
PAGES["image-studio"] = async m => {
  const [cur, allItems] = await Promise.all([selectedItem(), api("items")]);
  const uploads = allItems.filter(i => i.kind === "upload");
  const header = renderChrome(
    "Image Studio",
    "Image Studio",
    "Upload a photograph, screenshot or chart and mark the evidence for your answer.",
    `<a class="btn" href="#question-builder">Build questions &nbsp;→</a>`
  );
  m.innerHTML = header + `<div id="studio"></div>`;
  const st = $("#studio");
  if (cur && cur.kind === "upload") return studio(cur);
  dropzone();

  function dropzone() {
    st.innerHTML = `<div class="card"><div class="dz" id="dz"><p style="font-size:17px;color:var(--ink)"><b>Drag and drop</b> a PNG, JPEG or WebP image here</p><p class="muted">Files stay local until you start an authorised live run. Uploaded images are never auto-trusted.</p><label class="btn sec" style="display:inline-flex;cursor:pointer;margin-top:8px">Choose file<input type="file" id="f" accept="image/png,image/jpeg,image/webp" hidden></label></div><div id="err"></div>${uploads.length ? `<div class="divider"></div><h3>Recent uploaded images</h3><div class="row">${uploads.slice(0, 8).map(u => `<button type="button" class="chip-btn" data-up="${u.id}">${esc(u.label || "Upload #" + u.id)} · ${esc(u.status)}</button>`).join("")}</div>` : ""}</div>`;
    const up = async file => {
      try {
        if (!file) return;
        const it = await api("upload", { data: await b64file(file), dataset: S.dataset || "My dataset", label: file.name || "Uploaded image" });
        select(it.id);
        studio(it);
      } catch (e) { $("#err").innerHTML = msg("err", e.message); }
    };
    $("#f").onchange = e => up(e.target.files[0]);
    const dz = $("#dz");
    dz.ondragover = e => { e.preventDefault(); dz.classList.add("drag"); };
    dz.ondragleave = () => dz.classList.remove("drag");
    dz.ondrop = e => { e.preventDefault(); dz.classList.remove("drag"); up(e.dataTransfer.files[0]); };
    document.querySelectorAll("[data-up]").forEach(btn => {
      btn.onclick = async () => {
        try { const it = await api("items/" + btn.dataset.up); select(it.id); studio(it); }
        catch (e) { fail(e); }
      };
    });
  }

  async function studio(it) {
    let boxes = (await api(`items/${it.id}/annotations`)).map(b => ({ x: b.x, y: b.y, w: b.w, h: b.h, label: b.label }));
    let zoom = 1, selB = boxes.length ? 0 : -1, drag = null;
    const W = (it.provenance.size || [640, 480])[0], Hh = (it.provenance.size || [640, 480])[1];

    function posDesc(b) {
      const cx = b.x + b.w / 2, cy = b.y + b.h / 2;
      return `${cy < Hh / 2 ? "Top" : "Bottom"} ${cx < W / 2 ? "left" : "right"}`;
    }

    st.innerHTML = `
    <div class="grid g-studio">
      <div class="card">
        <div class="row between" style="margin-bottom:14px">
          <h2>${esc(it.label || "Uploaded image")}</h2>
          <div class="row">
            <label class="inline" style="margin:0">Zoom
              <button type="button" class="btn sec sm" id="zm-out" aria-label="Zoom out">−</button>
              <input type="range" id="zm" min="0.25" max="2.5" step="0.05" value="1" style="width:96px">
              <button type="button" class="btn sec sm" id="zm-in" aria-label="Zoom in">+</button>
              <span class="muted" id="zm-lbl" style="min-width:42px;font-size:13px">100%</span>
            </label>
            <button type="button" class="btn sec sm" id="zm-fit">Fit</button>
            <button type="button" class="btn sec sm" id="rep">Replace image</button>
            <button type="button" class="btn sec sm" id="newu">New upload</button>
            <input type="file" id="repf" hidden accept="image/png,image/jpeg,image/webp">
          </div>
        </div>
        <div class="anno-wrap" id="aw"><div class="anno" id="an"><img id="im" src="/api/items/${it.id}/image?t=${Date.now()}" alt="Uploaded visual" draggable="false"><svg id="sv2"></svg></div></div>
        <div class="row between" style="margin-top:14px">
          <span class="muted" id="dims">${boxes.length} regions &nbsp;/&nbsp; ${W} × ${Hh} px</span>
          <div class="row"><button type="button" class="btn sec sm" id="del">Remove selected</button><button type="button" class="btn sec sm" id="sv">Save regions</button></div>
        </div>
        <div id="em"></div>
      </div>
      <div class="card">
        <h2>Image labels</h2>
        <label for="cat">Task type</label>
        <select id="cat"><option ${it.category === "object counting" ? "selected" : ""}>object counting</option><option ${it.category === "spatial reasoning" ? "selected" : ""}>spatial reasoning</option><option ${it.category === "chart interpretation" ? "selected" : ""}>chart interpretation</option><option ${it.category === "text reading" ? "selected" : ""}>text reading</option><option ${it.category === "interface states" ? "selected" : ""}>interface states</option></select>
        <label class="inline"><input type="checkbox" id="scan" ${it.is_scanned_chart ? "checked" : ""}> Scanned chart without CSV (requires human review)</label>
        <label>Regions (drag on canvas to draw, drag inside box to move)</label>
        <div id="lst"></div>
        <div id="lbl-chips" class="row" style="margin-top:8px"></div>
        <label for="qq">Question</label>
        <input id="qq" value="${esc(it.question)}" placeholder="How many blue circles are there?">
        <div class="split">
          <div><label for="lb">Count regions labelled</label><input id="lb" placeholder="blue circle"></div>
          <div style="display:flex;align-items:flex-end"><button type="button" class="btn sec sm full" id="cnt">Count regions</button></div>
        </div>
        <label for="ha">Or human-verified answer</label>
        <div class="row"><input id="ha" value="${esc(it.expected || "")}" style="flex:1"><button type="button" class="btn sec sm" id="hum">Save answer</button></div>
        <p class="muted" style="font-size:13px;margin:12px 0">These labels are for reviewers only. The model sees the original image.</p>
        <div id="rs">${it.expected ? msg("ok", `Saved "${it.expected}" (${it.provenance.rule}).`) : msg("warn", "Unresolved: add region count or human answer before scoring.")}</div>
        <div class="row" style="margin-top:14px"><a class="btn sec full" href="#verification">Verify &amp; approve in Studio</a></div>
      </div>
    </div>`;

    const im = $("#im"), svg = $("#sv2");
    const setZoom = z => {
      zoom = Math.max(0.25, Math.min(2.5, Number(z.toFixed(2))));
      $("#zm").value = zoom;
      $("#zm-lbl").textContent = Math.round(zoom * 100) + "%";
      fit();
    };
    const fit = () => {
      im.style.width = W * zoom + "px";
      svg.setAttribute("width", W * zoom);
      svg.setAttribute("height", Hh * zoom);
      svg.setAttribute("viewBox", `0 0 ${W} ${Hh}`);
      drawSvg();
    };
    function drawSvg() {
      svg.innerHTML = boxes.map((b, i) =>
        `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" fill="${i === selB ? "rgba(229,72,77,.14)" : "rgba(9,106,224,.12)"}" stroke="${i === selB ? "#E5484D" : "#096AE0"}" stroke-width="${2.5 / zoom}" rx="4"/>` +
        `<text x="${b.x + 4}" y="${Math.max(14 / zoom, b.y - 5 / zoom)}" font-size="${13 / zoom}" font-weight="600" fill="${i === selB ? "#B42318" : "#096AE0"}">${esc(b.label || "unlabelled")}</text>`
      ).join("");
      $("#dims").textContent = `${boxes.length} regions  /  ${W} × ${Hh} px`;
    }
    function drawChips() {
      const uniq = [...new Set(boxes.map(b => (b.label || "").trim()).filter(Boolean))];
      $("#lbl-chips").innerHTML = uniq.map(l => `<button type="button" class="chip-btn" data-chip="${esc(l)}">Use "${esc(l)}"</button>`).join("");
      document.querySelectorAll("[data-chip]").forEach(btn => {
        btn.onclick = () => { $("#lb").value = btn.dataset.chip; };
      });
    }
    function drawList() {
      $("#lst").innerHTML = boxes.length
        ? `<div style="max-height:190px;overflow:auto">${boxes.map((b, i) =>
            `<div class="row" style="margin:6px 0;gap:8px"><span class="pill ${i === selB ? "live" : ""}">${String(i + 1).padStart(2, "0")}</span><input data-i="${i}" value="${esc(b.label)}" placeholder="label" aria-label="Label ${i + 1}" style="flex:1;min-width:90px"><span class="muted" style="font-size:12px">${posDesc(b)}</span><button type="button" class="icon-del" data-del="${i}" aria-label="Delete region ${i + 1}" title="Delete region">×</button></div>`
          ).join("")}</div>`
        : `<div class="empty" style="padding:14px">Draw a rectangle on the image to add a region.</div>`;
      document.querySelectorAll("#lst input").forEach(e => {
        e.oninput = () => {
          boxes[+e.dataset.i].label = e.value;
          const t = svg.querySelectorAll("text")[+e.dataset.i];
          if (t) t.textContent = e.value || "unlabelled";
          drawChips();
        };
        e.onfocus = () => {
          selB = +e.dataset.i;
          document.querySelectorAll("#lst .pill").forEach((p, idx) => p.classList.toggle("live", idx === selB));
          drawSvg();
        };
      });
      document.querySelectorAll("[data-del]").forEach(btn => {
        btn.onclick = () => {
          const i = +btn.dataset.del;
          boxes.splice(i, 1);
          selB = boxes.length ? Math.min(i, boxes.length - 1) : -1;
          draw();
        };
      });
      drawChips();
    }
    function draw() { drawSvg(); drawList(); }

    const pt = e => { const r = svg.getBoundingClientRect(); return [(e.clientX - r.left) / zoom, (e.clientY - r.top) / zoom]; };
    svg.onpointerdown = e => {
      const [x, y] = pt(e);
      svg.setPointerCapture(e.pointerId);
      let hit = -1;
      for (let i = boxes.length - 1; i >= 0; i--) {
        const b = boxes[i];
        if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) { hit = i; break; }
      }
      if (hit >= 0) { selB = hit; drag = { mode: "move", ox: x - boxes[hit].x, oy: y - boxes[hit].y }; }
      else {
        const cx = Math.max(0, Math.min(W, x)), cy = Math.max(0, Math.min(Hh, y));
        boxes.push({ x: cx, y: cy, w: 1, h: 1, label: "" });
        selB = boxes.length - 1;
        drag = { mode: "new", sx: cx, sy: cy };
      }
      draw();
    };
    svg.onpointermove = e => {
      if (!drag) return;
      const [x, y] = pt(e), b = boxes[selB];
      if (drag.mode === "move") {
        b.x = Math.max(0, Math.min(W - b.w, x - drag.ox));
        b.y = Math.max(0, Math.min(Hh - b.h, y - drag.oy));
      } else {
        const cx = Math.max(0, Math.min(W, x)), cy = Math.max(0, Math.min(Hh, y));
        b.x = Math.min(cx, drag.sx);
        b.y = Math.min(cy, drag.sy);
        b.w = Math.abs(cx - drag.sx);
        b.h = Math.abs(cy - drag.sy);
      }
      drawSvg();
    };
    svg.onpointerup = () => {
      if (!drag) return;
      drag = null;
      if (boxes[selB] && (boxes[selB].w < 4 || boxes[selB].h < 4)) { boxes.splice(selB, 1); selB = -1; }
      draw();
    };
    $("#zm").oninput = e => setZoom(+e.target.value);
    $("#zm-in").onclick = () => setZoom(zoom + 0.15);
    $("#zm-out").onclick = () => setZoom(zoom - 0.15);
    $("#zm-fit").onclick = () => {
      const aw = $("#aw");
      const targetW = Math.max(200, (aw ? aw.clientWidth : 600) - 24);
      setZoom(Math.min(1, targetW / W));
    };
    $("#del").onclick = () => { if (selB >= 0) { boxes.splice(selB, 1); selB = boxes.length ? Math.min(selB, boxes.length - 1) : -1; draw(); } else toast("Select a region first."); };
    $("#sv").onclick = async () => {
      try {
        await api(`items/${it.id}/annotations`, { boxes });
        $("#em").innerHTML = msg("ok", "Regions saved separately from image pixels.");
        $("#rs").innerHTML = msg("warn", "Regions updated. Click Count regions or Save answer to resolve the answer key.");
      } catch (e) { $("#em").innerHTML = msg("err", e.message); }
    };
    $("#cnt").onclick = async () => {
      try {
        await api(`items/${it.id}/annotations`, { boxes });
        const r = await api(`items/${it.id}/resolve`, { question: $("#qq").value, mode: "count_regions", label: $("#lb").value, category: $("#cat").value, is_scanned_chart: $("#scan").checked });
        $("#ha").value = r.expected || "";
        $("#rs").innerHTML = msg("ok", `Answer ${r.expected} (${r.provenance.rule}).`);
      } catch (e) { $("#rs").innerHTML = msg("err", e.message); }
    };
    $("#hum").onclick = async () => {
      try {
        const r = await api(`items/${it.id}/resolve`, { question: $("#qq").value, mode: "human", answer: $("#ha").value, category: $("#cat").value, is_scanned_chart: $("#scan").checked });
        $("#rs").innerHTML = msg("ok", `Saved "${r.expected}" (${r.provenance.rule}).`);
      } catch (e) { $("#rs").innerHTML = msg("err", e.message); }
    };
    $("#rep").onclick = () => $("#repf").click();
    $("#newu").onclick = dropzone;
    $("#repf").onchange = async e => {
      try { const r = await api(`items/${it.id}/replace`, { data: await b64file(e.target.files[0]) }); toast("Image replaced; regions and approval reset."); studio(r); }
      catch (er) { $("#em").innerHTML = msg("err", er.message); }
    };
    im.onload = fit;
    draw();
    fit();
  }
};

// ---------------------------------------------------------------- 04 Chart Builder
PAGES["chart-builder"] = async m => {
  const CHART_TYPES = [
    ["line", "Line graph"], ["bar", "Bar chart"], ["grouped_bar", "Grouped bar"],
    ["pie", "Pie chart"], ["scatter", "Scatter plot"],
  ];
  m.innerHTML = renderChrome(
    "Chart Builder",
    "Chart Builder",
    "Import a CSV or generate values. Only the rendered chart goes to the model.",
    `<a class="btn" href="#question-builder">Build questions &nbsp;→</a>`
  ) + `
  <div class="grid g12">
    <div class="card">
      <h2>Chart data</h2>
      <div class="row" style="margin-bottom:10px">
        <label class="btn sec sm" style="margin:0;cursor:pointer">Import CSV<input type="file" id="csvfile" accept=".csv,text/csv" hidden></label>
        <button type="button" class="btn sec sm" id="ex">Load B2.csv</button>
      </div>
      <div class="row" style="margin-bottom:10px">
        <select id="gen-ct" aria-label="Chart type for random data" style="flex:1">${CHART_TYPES.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
        <button type="button" class="btn sec sm" id="genrnd">Generate</button>
      </div>
      <textarea id="csv" placeholder="Month,Orders&#10;January,40&#10;February,65&#10;March,74&#10;April,55&#10;May,75"></textarea>
      <div class="row" style="margin-top:8px"><button type="button" class="btn sec sm full" id="prev">Map columns &amp; options</button></div>
      <div id="map"></div>
      <div id="cell-tbl"></div>
    </div>
    <div class="grid">
      <div class="card">
        <div class="row between"><h2>Chart preview</h2><span class="muted" id="ch-type-lbl">Ready</span></div>
        <div id="ch-img"><div class="empty">Import a CSV (or click Load B2.csv) and create a chart to preview it here.</div></div>
      </div>
      <div class="card grad-blue">
        <div class="row between" style="align-items:flex-end">
          <div style="flex:1;min-width:220px">
            <div class="muted" id="ch-prov">Calculated from data</div>
            <h2 id="ch-q" style="margin:6px 0">Which month had the most orders?</h2>
            <div id="ch-ans">Select or create a chart to see the verified answer.</div>
          </div>
          <div><a class="btn white" href="#verification">Verify answer</a></div>
        </div>
      </div>
    </div>
  </div>`;

  const ta = $("#csv");
  $("#csvfile").onchange = async e => { const f = e.target.files[0]; if (f) { ta.value = await f.text(); $("#prev").click(); } };
  $("#ex").onclick = async () => {
    try { const r = await api("fixtures/b2-csv"); ta.value = r.csv; $("#prev").click(); }
    catch (e) { fail(e); }
  };
  $("#genrnd").onclick = async () => {
    const btn = $("#genrnd");
    btn.disabled = true;
    try {
      const ctype = $("#gen-ct").value || "line";
      const it = await api("chart/random", { chart_type: ctype, dataset: S.dataset || "My dataset" });
      if (it.source_csv) ta.value = it.source_csv;
      select(it.id);
      showChart(it);
    } catch (e) { fail(e); }
    finally { btn.disabled = false; }
  };

  $("#prev").onclick = async () => {
    try {
      const p = await api("csv-preview", { csv: ta.value });
      const opts = p.header.map(h => `<option>${esc(h)}</option>`).join("");
      const initCt = $("#gen-ct").value || "line";
      $("#map").innerHTML = `
        <div class="split">
          <div><label for="lc">Label / X column</label><select id="lc">${opts}</select></div>
          <div><label for="vc">Value / Y column</label><select id="vc">${opts}</select></div>
        </div>
        <div class="split">
          <div><label for="ct">Chart type</label><select id="ct">${CHART_TYPES.map(([v, l]) => `<option value="${v}" ${v === initCt ? "selected" : ""}>${l}</option>`).join("")}</select></div>
          <div><label for="qk">Question</label><select id="qk"><option value="max_label">Highest</option><option value="min_label">Lowest</option><option value="abs_diff">Difference between two</option><option value="total">Total</option><option value="trend">Trend</option><option value="share_pct">Slice share % (pie)</option><option value="series_max">Top series (grouped)</option></select></div>
        </div>
        <div id="gb-cols" hidden>
          <label>Series columns (pick 2–4 numeric columns)</label>
          <div class="row">${p.header.map((h, idx) => `<label class="inline"><input type="checkbox" class="gb-vc" value="${esc(h)}" ${idx > 0 && idx <= 4 ? "checked" : ""}> ${esc(h)}</label>`).join("")}</div>
        </div>
        <div id="sc-col" hidden>
          <label for="plc">Point label column (optional)</label>
          <select id="plc"><option value="">Auto-detect or P1, P2…</option>${opts}</select>
        </div>
        <div class="split" id="ab" hidden>
          <div><label for="qa">First label</label><select id="qa"></select></div>
          <div id="qb-wrap"><label for="qb">Second label</label><select id="qb"></select></div>
        </div>
        <label for="ti">Title (optional)</label><input id="ti" placeholder="Auto">
        <button type="button" class="btn full" id="mk" style="margin-top:12px">Render chart</button>`;
      if (p.header.length > 1) $("#vc").selectedIndex = 1;
      const syncLabels = () => {
        const li = Math.max(0, p.header.indexOf($("#lc").value));
        const vals = p.rows.map(r => r[li]);
        $("#qa").innerHTML = vals.map(v => `<option>${esc(v)}</option>`).join("");
        $("#qb").innerHTML = vals.map((v, i) => `<option ${i === vals.length - 1 ? "selected" : ""}>${esc(v)}</option>`).join("");
      };
      const syncCt = () => {
        const ct = $("#ct").value;
        $("#gen-ct").value = ct;
        $("#gb-cols").hidden = ct !== "grouped_bar";
        $("#sc-col").hidden = ct !== "scatter";
      };
      const syncQk = () => {
        const qk = $("#qk").value;
        $("#ab").hidden = !["abs_diff", "share_pct"].includes(qk);
        $("#qb-wrap").hidden = qk === "share_pct";
      };
      $("#lc").onchange = syncLabels;
      $("#ct").onchange = syncCt;
      $("#qk").onchange = syncQk;
      syncLabels();
      syncCt();
      syncQk();
      $("#mk").onclick = async () => {
        try {
          const ct = $("#ct").value;
          const payload = {
            csv: ta.value, label_col: $("#lc").value, value_col: $("#vc").value,
            chart_type: ct, title: $("#ti").value, qkind: $("#qk").value,
            qparams: ["abs_diff", "share_pct"].includes($("#qk").value) ? { a: $("#qa").value, b: $("#qb").value } : {},
            dataset: S.dataset || "My dataset",
          };
          if (ct === "grouped_bar") {
            payload.value_cols = [...document.querySelectorAll(".gb-vc:checked")].map(x => x.value);
          }
          if (ct === "scatter" && $("#plc").value) {
            payload.point_label_col = $("#plc").value;
          }
          const it = await api("chart", payload);
          select(it.id);
          showChart(it);
        } catch (e) { $("#ch-img").innerHTML = msg("err", e.message); }
      };
    } catch (e) { $("#map").innerHTML = msg("err", e.message); }
  };

  function specToCsv(spec) {
    if (!spec || !spec.labels) return "";
    if (spec.type === "grouped_bar" && spec.series) {
      return [spec.x_name, ...spec.series].join(",") + "\n" +
        spec.labels.map((l, i) => [l, ...spec.series_values.map(sv => sv[i])].join(",")).join("\n");
    }
    if (spec.type === "scatter" && spec.x_values) {
      return `Point,${spec.x_name},${spec.y_name}\n` +
        spec.labels.map((l, i) => `${l},${spec.x_values[i]},${spec.values[i]}`).join("\n");
    }
    return `${spec.x_name},${spec.y_name}\n` + spec.labels.map((l, i) => `${l},${spec.values[i]}`).join("\n");
  }

  function showChart(it) {
    $("#gen-ct").value = it.spec.type;
    if (!ta.value.trim()) ta.value = specToCsv(it.spec);
    $("#ch-type-lbl").textContent = `${it.spec.type} · ${it.status} · rev ${it.revision}`;
    $("#ch-img").innerHTML = imgBox(it.id);
    $("#ch-prov").textContent = `Calculated from source data · ${it.provenance.rule || ""}`;
    $("#ch-q").textContent = it.question;
    $("#ch-ans").innerHTML = `Expected answer: <b>${esc(it.expected)}</b> &nbsp; ${badge(it)}`;
    const isGrouped = it.spec.type === "grouped_bar";
    const isScatter = it.spec.type === "scatter";
    $("#cell-tbl").innerHTML = `
      <div class="divider"></div>
      <div class="row between" style="margin-bottom:8px">
        <h3 style="margin:0">Edit source values</h3>
        ${!isGrouped && !isScatter ? `<select id="sw-ct" aria-label="Switch chart type" style="width:auto;padding:6px 12px">${["line", "bar", "pie"].map(t => `<option value="${t}" ${it.spec.type === t ? "selected" : ""}>${t}</option>`).join("")}</select>` : ""}
      </div>
      <p class="muted" style="font-size:12px;margin:0 0 8px">Changing any cell re-renders the PNG, recomputes the answer and invalidates any previous approval.</p>
      ${wrapTable(`<table>
        <tr><th>${isScatter ? "Point" : esc(it.spec.x_name)}</th>${isScatter ? `<th>${esc(it.spec.x_name)}</th>` : ""}${isGrouped ? it.spec.series.map(s => `<th>${esc(s)}</th>`).join("") : `<th>${esc(it.spec.y_name)}</th>`}</tr>
        ${it.spec.labels.map((l, r) => `<tr>
          <td><input data-r="${r}" data-f="label" value="${esc(l)}" aria-label="Row ${r + 1} label"></td>
          ${isScatter ? `<td class="muted">${esc(it.spec.x_values[r])}</td>` : ""}
          ${isGrouped ? it.spec.series_values.map((sv, si) => `<td><input data-r="${r}" data-f="value" data-s="${si}" value="${esc(sv[r])}" aria-label="Row ${r + 1} series ${si + 1}"></td>`).join("")
            : `<td><input data-r="${r}" data-f="value" data-s="0" value="${esc(it.spec.values[r])}" aria-label="Row ${r + 1} value"></td>`}
        </tr>`).join("")}
      </table>`)}
      <div id="emsg"></div>`;
    if ($("#sw-ct")) {
      $("#sw-ct").onchange = async () => {
        try {
          const u = await api(`items/${it.id}/cell`, { row: null, chart_type: $("#sw-ct").value });
          toast("Chart type switched. Earlier approval invalidated.");
          showChart(u);
        } catch (e) { $("#emsg").innerHTML = msg("err", e.message); $("#sw-ct").value = it.spec.type; }
      };
    }
    document.querySelectorAll("#cell-tbl input").forEach(inp => {
      inp.onchange = async () => {
        try {
          const u = await api(`items/${it.id}/cell`, { row: +inp.dataset.r, [inp.dataset.f]: inp.value, series: +(inp.dataset.s || 0) });
          toast("Chart updated. Earlier approval invalidated.");
          showChart(u);
        } catch (e) { $("#emsg").innerHTML = msg("err", e.message); }
      };
    });
  }

  if (S.sel) {
    const it = await selectedItem();
    if (it && it.kind === "chart") showChart(it);
  }
};

// ---------------------------------------------------------------- 05 Dataset Library
PAGES["dataset-library"] = async m => {
  const ds = await api("datasets");
  const curSelDs = ds.some(d => d.dataset === S.dataset) ? S.dataset : "";
  m.innerHTML = renderChrome(
    "Dataset Library",
    "Dataset Library",
    "Organise visuals, source data and reviewed questions into reusable test sets.",
    `<button class="btn" id="open-imp">Import dataset &nbsp;+</button>`
  ) + `
  <div class="card grad-blue" style="margin-bottom:20px">
    <div class="row between">
      <div>
        <h2 id="ds-name">${esc(curSelDs || "All datasets")}</h2>
        <div id="ds-meta" style="font-size:17px"></div>
      </div>
      <div class="row">
        <select id="ds-pick" style="width:210px;background:#fff"><option value="">All datasets</option>${ds.map(d => `<option value="${esc(d.dataset)}" ${d.dataset === curSelDs ? "selected" : ""}>${esc(d.dataset)} (${d.n})</option>`).join("")}</select>
        <button class="btn white" id="freeze">Freeze version</button>
        <a class="btn white" href="#benchmark">Run benchmark</a>
      </div>
    </div>
  </div>
  <div id="imp-box" class="card" style="margin-bottom:20px" hidden>
    <h2>Import &amp; dataset tools</h2>
    <div class="split">
      <div>
        <h3>Create dataset</h3>
        <div class="row"><input id="new-ds" placeholder="Dataset name" style="flex:1"><button class="btn sec sm" id="mk-ds">Create</button></div>
        <h3 style="margin-top:14px">Acceptance benchmark</h3>
        <button class="btn sec sm" id="imp-acc">Import Visual basics (8 acceptance tasks)</button>
      </div>
      <div>
        <h3>Bulk import questions CSV</h3>
        <textarea id="bulk-csv" placeholder="image,question,category,expected&#10;A1.png,How many blue circles are there?,object counting,2" style="min-height:80px"></textarea>
        <button class="btn sec sm" id="imp-csv" style="margin-top:8px">Import questions into selected dataset</button>
      </div>
    </div>
    <div id="imp-out"></div>
  </div>
  <div class="card" style="margin-bottom:20px">
    <div class="row">
      <input id="q" placeholder="Search questions, labels, answers" aria-label="Search" style="flex:1 1 200px">
      <select id="cat" aria-label="Category" style="flex:0 1 200px"><option value="">All categories</option><option>object counting</option><option>chart interpretation</option><option>spatial reasoning</option><option>text reading</option><option>interface states</option></select>
      <select id="stt" aria-label="Status" style="flex:0 1 160px"><option value="">Any status</option><option>verified</option><option>draft</option><option>needs_review</option><option>flagged</option></select>
    </div>
    <div id="sel-bar" class="row between" style="margin-top:12px" hidden></div>
  </div>
  <div id="cards" class="grid g3"></div>
  <div class="card" style="margin-top:20px">
    <div class="row between">
      <div><h2 style="margin-bottom:4px">Next step: independent verification</h2><p class="muted" style="margin:0">Only verified and approved items are included in scored benchmarks.</p></div>
      <a class="btn sec" href="#verification">Verification Studio &nbsp;→</a>
    </div>
  </div>`;

  $("#open-imp").onclick = () => { $("#imp-box").hidden = !$("#imp-box").hidden; };
  if (!ds.length) $("#imp-box").hidden = false;

  async function load() {
    const curDs = $("#ds-pick").value;
    S.dataset = curDs;
    localStorage.setItem("vb.dataset", curDs);
    const p = new URLSearchParams({ search: $("#q").value, category: $("#cat").value, status: $("#stt").value, dataset: curDs });
    const [items, latestDs] = await Promise.all([api("items?" + p), api("datasets")]);
    const info = latestDs.find(d => d.dataset === curDs);
    $("#ds-name").textContent = curDs || "All datasets";
    const vers = info && info.versions.length ? `Version ${info.versions[0].version} (${info.versions[0].count} frozen)` : "No frozen version yet";
    $("#ds-meta").textContent = info ? `${info.visuals} visuals   /   ${info.verified} verified questions   /   ${vers}` : `${items.length} items shown across ${latestDs.length} datasets`;

    const selObj = items.find(i => i.id === S.sel);
    if (selObj) {
      $("#sel-bar").hidden = false;
      $("#sel-bar").innerHTML = `<span class="muted">Selected: <b>#${selObj.id} ${esc(selObj.label || "Item")}</b></span><div class="row" style="gap:8px"><a class="btn sec sm" href="#question-builder">Edit question</a><a class="btn sec sm" href="#verification">Verify</a><a class="btn sec sm" href="#playground">Playground</a><a class="btn sec sm" href="#stress">Stress Lab</a></div>`;
    } else {
      $("#sel-bar").hidden = true;
    }

    $("#cards").innerHTML = items.length ? items.map(i => `
      <div class="card ds-card ${i.id === S.sel ? "sel" : ""}" data-id="${i.id}" tabindex="0">
        <div class="canvasbox" style="margin-bottom:14px"><img src="${i.thumb_url}" alt="${esc(i.label)}" style="height:170px;object-fit:contain"></div>
        <div class="row between" style="margin-bottom:4px"><h3 style="margin:0">${esc(i.label || "Item #" + i.id)}</h3>${!curDs ? `<span class="pill">${esc(i.dataset)}</span>` : ""}</div>
        <div class="muted" style="font-size:13px;min-height:38px">${esc(i.question || "(no question yet)")}</div>
        <div class="row between" style="margin-top:12px">${badge(i)}<span class="muted" style="font-size:12px">Key: <b>${esc(i.expected ?? "–")}</b> · rev ${i.revision}</span></div>
      </div>`).join("") : `<div class="card" style="grid-column:1/-1"><div class="empty">No matching visuals yet. Use Import dataset + or create one in Task Factory, Image Studio or Chart Builder.</div></div>`;

    document.querySelectorAll(".ds-card").forEach(el => {
      const pick = () => { select(+el.dataset.id); toast("Selected visual #" + el.dataset.id); load(); };
      el.onclick = pick;
      el.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
  }

  $("#ds-pick").onchange = load;
  ["q", "cat", "stt"].forEach(i => $("#" + i).oninput = load);
  $("#imp-acc").onclick = async () => {
    try { await api("datasets/import-acceptance", {}); S.dataset = "Visual basics"; toast("Imported Visual basics."); go(); }
    catch (e) { $("#imp-out").innerHTML = msg("err", e.message); }
  };
  $("#mk-ds").onclick = async () => {
    try { await api("datasets", { name: $("#new-ds").value }); S.dataset = $("#new-ds").value.trim(); toast("Dataset created."); go(); }
    catch (e) { $("#imp-out").innerHTML = msg("err", e.message); }
  };
  $("#imp-csv").onclick = async () => {
    try { const r = await api("datasets/import-csv", { csv: $("#bulk-csv").value, dataset: $("#ds-pick").value || "My dataset" }); $("#imp-out").innerHTML = msg("ok", `Imported ${r.created} questions.`); load(); }
    catch (e) { $("#imp-out").innerHTML = msg("err", e.message); }
  };
  $("#freeze").onclick = async () => {
    const targetDs = $("#ds-pick").value;
    if (!targetDs) return toast("Select a specific dataset in the dropdown to freeze a version.");
    try { const v = await api("datasets/versions", { dataset: targetDs }); toast(`Frozen ${v.dataset} ${v.label} (${v.count} items).`); load(); }
    catch (e) { fail(e); }
  };
  await load();
};

// ---------------------------------------------------------------- 06 Question Builder
PAGES["question-builder"] = async m => {
  const it = await selectedItem();
  m.innerHTML = renderChrome("Question Builder", "Question Builder", "Choose a question, define the answer format and send it for review.", `<a class="btn" href="#verification">Verify answers &nbsp;→</a>`);
  if (!it) return m.innerHTML += needSel();

  const related = (await api(`items?dataset=${encodeURIComponent(it.dataset)}`)).filter(x => x.image_hash === it.image_hash);
  const sugg = it.suggestions || [];

  m.innerHTML += `
  <div class="grid g2">
    <div class="card">
      <div class="row between"><h2>Source visual</h2><span class="muted">${esc(it.dataset)} · ${esc(it.label)}</span></div>
      ${imgBox(it.id)}
      <p class="muted" style="margin-top:12px">The model receives the image and one question at a time. ${badge(it)} · rev ${it.revision}</p>
      <h3>Questions on this visual (${related.length})</h3>
      ${related.map(q => `<button class="q-item ${q.id === it.id ? "on" : ""}" data-qid="${q.id}"><b>${esc(q.question || "(no question)")}</b><div class="muted" style="font-size:13px">Key: ${esc(q.expected ?? "–")} · ${esc(q.status)}</div></button>`).join("")}
    </div>
    <div class="card">
      <h2>Question editor</h2>
      <label for="q">Question</label><input id="q" value="${esc(it.question)}">
      <div class="split">
        <div><label for="cat">Category</label><select id="cat">${["object counting", "chart interpretation", "spatial reasoning", "text reading", "interface states"].map(c => `<option ${it.category === c ? "selected" : ""}>${c}</option>`).join("")}</select></div>
        <div><label for="fmt">Answer format</label><select id="fmt">${[["label", "Label / text"], ["number", "Number"], ["yes_no", "Yes / No"], ["multiple_choice", "Multiple choice"]].map(([v, l]) => `<option value="${v}" ${it.answer_format === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      </div>
      <div id="mc-box" ${it.answer_format === "multiple_choice" ? "" : "hidden"}>
        <label for="ch">Choices (comma-separated)</label><input id="ch" value="${esc((it.choices || []).join(", "))}" placeholder="January, February, March, May">
      </div>
      <div class="split">
        <div><label for="a">Answer key</label><input id="a" value="${esc(it.expected ?? "")}"></div>
        <div><label for="u">Unit (optional)</label><input id="u" value="${esc(it.unit || "")}" placeholder="orders, %, $"></div>
      </div>
      <div class="split">
        <div><label for="t">Numeric tolerance (0 = exact)</label><input id="t" type="number" step="any" value="${it.tolerance || 0}"></div>
        <div><label for="df">Difficulty</label><select id="df">${["easy", "medium", "hard"].map(d => `<option ${it.difficulty === d ? "selected" : ""}>${d}</option>`).join("")}</select></div>
      </div>
      <p class="muted" style="font-size:13px">Provenance: ${esc((it.provenance || {}).rule || "–")}</p>
      <div class="row" style="margin-top:14px">
        <button type="button" class="btn sec" id="sv">Save changes</button>
        <button type="button" class="btn sec" id="addq">Add question +</button>
        ${it.kind === "upload" ? `<a class="btn sec" href="#image-studio">Edit image regions</a>` : ""}
        <button type="button" class="btn bad sm" id="fl">${it.flagged ? "Unflag" : "Flag"}</button>
      </div>
      <div id="o"></div>
      ${sugg.length ? `<h3>Deterministic suggestions</h3>${sugg.map((s, i) => `<div class="row between" style="margin:6px 0;padding:8px 12px;background:#F8FAFD;border-radius:12px"><span style="flex:1">${esc(s.question)} <b>(${esc(s.answer)})</b></span><button type="button" class="btn sec sm" data-si="${i}">Use</button></div>`).join("")}` : ""}
    </div>
  </div>`;

  $("#fmt").onchange = () => { $("#mc-box").hidden = $("#fmt").value !== "multiple_choice"; };
  document.querySelectorAll("[data-qid]").forEach(b => b.onclick = () => { select(+b.dataset.qid); go(); });
  const payload = () => ({
    question: $("#q").value, expected: $("#a").value, tolerance: $("#t").value,
    category: $("#cat").value, answer_format: $("#fmt").value,
    choices: $("#ch").value.split(",").map(s => s.trim()).filter(Boolean),
    unit: $("#u").value, difficulty: $("#df").value,
  });
  $("#sv").onclick = async () => { try { await api(`items/${it.id}/question`, payload()); toast("Saved; earlier approval invalidated."); go(); } catch (e) { $("#o").innerHTML = msg("err", e.message); } };
  $("#addq").onclick = async () => { try { const u = await api(`items/${it.id}/clone-question`, payload()); select(u.id); toast("Added new question on this visual."); go(); } catch (e) { $("#o").innerHTML = msg("err", e.message); } };
  $("#fl").onclick = async () => { try { await api(`items/${it.id}/flag`, { on: !it.flagged }); go(); } catch (e) { $("#o").innerHTML = msg("err", e.message); } };
  document.querySelectorAll("[data-si]").forEach(b => b.onclick = async () => {
    try {
      const s = sugg[+b.dataset.si];
      await api(`items/${it.id}/question`, { question: s.question, expected: s.answer, qkind: s.qkind || null, qparams: s.qparams || null });
      go();
    } catch (e) { $("#o").innerHTML = msg("err", e.message); }
  });
};

// ---------------------------------------------------------------- 07 Verification Studio
PAGES.verification = async m => {
  const it = await selectedItem();
  m.innerHTML = renderChrome("Verification Studio", "Verification Studio", "Check each answer against its source before including it in a scored test.", `<a class="btn" href="#playground">Open Playground &nbsp;→</a>`);
  if (!it) return m.innerHTML += needSel();
  const hist = await api(`items/${it.id}/history`);
  const stale = hist.find(h => !h.valid && h.reason);

  m.innerHTML += `
  <div class="grid g-verify">
    <div class="card">
      <div class="row between"><h2>${esc(it.label)}</h2>${badge(it)}</div>
      ${imgBox(it.id)}
      <h3>${esc(it.question || "(no question)")}</h3>
      <p class="muted">Revision ${it.revision} · Provenance: ${esc((it.provenance || {}).rule || "–")}</p>
      ${stale ? msg("warn", "Earlier approval invalidated: " + stale.reason) : ""}
    </div>
    <div class="card">
      <h2>Answer evidence</h2>
      <div class="inner-box grad-mint" style="margin-bottom:16px">
        <div class="muted" style="font-size:13px">Stored key (${esc(it.answer_format)})</div>
        <div class="stat" style="margin:6px 0">${esc(it.expected ?? "unresolved")}</div>
        <div style="font-size:13px">${esc((it.provenance || {}).rule || "")}</div>
      </div>
      <div id="rep">${it.status === "verified" ? msg("ok", "This revision is verified & locked for Benchmark Studio. You can re-run checks anytime.") : `<div class="empty">Run verification to run independent pixel &amp; source checks.</div>`}</div>
      <div class="row" style="margin-top:18px">
        <button type="button" class="btn sec" id="vf">Run verification</button>
        <button type="button" class="btn bad sm" id="fl">${it.flagged ? "Unflag" : "Flag issue"}</button>
        <button type="button" class="btn" id="ap" disabled style="flex:1">Approve &amp; lock</button>
      </div>
    </div>
  </div>`;

  $("#vf").onclick = async () => {
    const btn = $("#vf");
    btn.disabled = true;
    try {
      const r = await api(`items/${it.id}/verify`, {});
      $("#rep").innerHTML = r.checks.map(c => `<div class="check"><b>${c.ok ? "✅" : "❌"}</b><div><b>${esc(c.name)}</b><div class="muted" style="font-size:13px">${esc(c.detail)}</div></div></div>`).join("") +
        (r.evidence ? `<h3>Exact source values</h3>${wrapTable(`<table>${r.evidence.map(e => `<tr><td>${esc(e.label)}</td><td><b>${esc(e.value)}</b></td></tr>`).join("")}</table>`)}` : "") +
        (r.ok ? msg("ok", "All checks passed. Ready to approve.") : msg("err", "Checks failed. Fix data or key before approving."));
      $("#ap").disabled = !r.ok;
    } catch (e) { fail(e); }
    finally { btn.disabled = false; }
  };
  $("#ap").onclick = async () => {
    const btn = $("#ap");
    btn.disabled = true;
    try { await api(`items/${it.id}/approve`, {}); toast("Verified and approved."); go(); }
    catch (e) { fail(e); btn.disabled = false; }
  };
  $("#fl").onclick = async () => { try { await api(`items/${it.id}/flag`, { on: !it.flagged }); go(); } catch (e) { fail(e); } };
};

// ---------------------------------------------------------------- 08 Playground
PAGES.playground = async m => {
  const it = await selectedItem();
  const st = S.status;
  m.innerHTML = renderChrome("Playground", "Playground", "Send the stripped image and question to one model, then inspect its response.", `<a class="btn" href="#dataset-library">Change task</a>`);
  if (!it) {
    const all = await api("items");
    if (!all.length) return (m.innerHTML += needSel());
    m.innerHTML += `
      <div class="card">
        <h2>Pick a task to test</h2>
        <p class="muted">Select any visual below or open Dataset Library.</p>
        <div class="grid g3">${all.slice(0, 6).map(x => `
          <div class="card ds-card" data-pick="${x.id}" tabindex="0">
            <div class="canvasbox" style="margin-bottom:10px"><img src="${x.thumb_url}" alt="${esc(x.label)}" style="height:130px;object-fit:contain"></div>
            <b>${esc(x.label || "Item #" + x.id)}</b>
            <div class="muted" style="font-size:13px;margin:4px 0 8px">${esc(x.question || "(no question)")}</div>
            ${badge(x)}
          </div>`).join("")}</div>
      </div>`;
    document.querySelectorAll("[data-pick]").forEach(el => {
      const pick = () => { select(+el.dataset.pick); go(); };
      el.onclick = pick;
      el.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
    return;
  }

  const defModel = defaultModelId(S.playModel);
  m.innerHTML += `
  <div class="grid g-verify">
    <div class="card">
      <div class="row between"><h2>What the model sees</h2><span class="pill live">Stripped pixels + question only</span></div>
      ${imgBox(it.id)}
      <p class="muted" style="font-size:13px;margin-top:10px">${esc(it.dataset)} · ${esc(it.label)} · ${badge(it)}</p>
      <h3>${esc(it.question || "(no question)")}</h3>
      <div class="boundary-box">
        <div><b>Outbound payload boundary:</b> stripped ${esc(it.mime || "PNG")} pixels (metadata/EXIF/tEXt removed) + question + 1-line output instruction.</div>
        <div class="muted" style="margin-top:4px">Withheld locally: filename, dataset (${esc(it.dataset)}), expected key, annotations, CSV source &amp; API keys.</div>
      </div>
    </div>
    <div class="card">
      <h2>Evaluation</h2>
      <label for="md">Model</label>
      <select id="md">${st.models.map(x => `<option value="${x.id}" ${x.id === defModel ? "selected" : ""}>${esc(modelOptionText(x))}</option>`).join("")}<option value="human" ${defModel === "human" ? "selected" : ""}>Human (enter answer)</option></select>
      <div id="md-note" class="muted" style="font-size:13px;margin-top:6px"></div>
      <div id="sd-wrap"><label class="inline" style="margin-top:10px"><input type="checkbox" id="sd"> Allow seeded simulation for unseen tasks</label></div>
      <div id="hm" hidden><label for="ha">Your answer</label><input id="ha" placeholder="Type your answer"></div>
      <div id="o" style="margin-top:14px"><div class="empty">Click Run question to test the selected model.</div></div>
      <div class="row" style="margin-top:18px">
        <button type="button" class="btn sec" id="go" style="flex:1">Run question</button>
        <a class="btn" href="#failures">Inspect errors &nbsp;→</a>
      </div>
    </div>
  </div>`;

  const syncModelUi = () => {
    const val = $("#md").value;
    S.playModel = val;
    localStorage.setItem("vb.playModel", val);
    const info = st.models.find(x => x.id === val);
    $("#hm").hidden = val !== "human";
    $("#sd-wrap").hidden = val === "human" || Boolean(info && info.live);
    if (val === "human") {
      $("#md-note").textContent = "Human baseline mode: your answer stays local and is compared against the verified key.";
    } else if (info && info.live) {
      $("#md-note").innerHTML = info.ready
        ? `Live API mode using <b>${esc(info.model)}</b>. Errors surface directly without mock fallback.`
        : `Not connected. <a href="#settings">Configure key in Settings</a>.`;
    } else {
      $("#md-note").textContent = "Offline simulation adapter (scripted or seeded).";
    }
  };
  $("#md").onchange = syncModelUi;
  syncModelUi();

  $("#go").onclick = async () => {
    const md = $("#md").value;
    if (md === "human" && !$("#ha").value.trim()) {
      return ($("#o").innerHTML = msg("warn", "Enter an answer first."));
    }
    const btn = $("#go");
    btn.disabled = true;
    const info = st.models.find(x => x.id === md);
    $("#o").innerHTML = `<p class="muted"><span class="spinner"></span> ${info && info.live ? `Calling live ${esc(info.model)}…` : "Waiting for stateless response…"}</p>`;
    try {
      let r;
      if (md === "human") {
        const val = $("#ha").value;
        const ok = val.trim().toLowerCase() === String(it.expected || "").trim().toLowerCase();
        r = { ok: true, raw: val, simulated: false, human: true, scored: it.status === "verified", expected: it.expected, score: { verdict: ok ? "correct" : "wrong" }, provenance: it.provenance };
      } else {
        r = await api(`items/${it.id}/play`, { model: md, seed: $("#sd").checked ? "1" : null });
      }
      if (!r.ok) {
        return ($("#o").innerHTML = msg(r.kind === "timeout" ? "warn" : "err", r.message) +
          `<div class="muted" style="font-size:12px">No fallback mock response was generated.${r.kind === "unavailable" || r.kind === "error" ? ' <a href="#settings">Check Settings</a>' : ""}</div>`);
      }
      const verdict = r.scored ? r.score.verdict : "unscored";
      const cls = verdict === "correct" ? "grad-mint" : "grad-peach";
      const modePill = r.simulated
        ? '<span class="pill sim">Simulated</span>'
        : r.human
          ? '<span class="pill">Human</span>'
          : `<span class="pill live">Live · ${esc(info ? info.model : r.model)}</span>`;
      $("#o").innerHTML = `
        <div class="inner-box ${cls}">
          <div class="row between">
            <b>${verdict === "correct" ? "Correct" : verdict === "unscored" ? "Unscored (not verified)" : "Incorrect"}</b>
            ${modePill}
          </div>
          <div class="split" style="margin-top:12px">
            <div><div class="muted" style="font-size:12px">Model response</div><div style="font-size:24px;font-weight:500">${esc(r.raw)}</div></div>
            <div><div class="muted" style="font-size:12px">Expected answer</div><div style="font-size:24px;font-weight:500">${esc(r.expected ?? "–")}</div></div>
          </div>
          ${r.latency_ms ? `<div class="muted" style="font-size:12px;margin-top:8px">Latency: ${r.latency_ms} ms</div>` : ""}
        </div>
        ${!r.scored ? `<p class="muted" style="font-size:13px;margin-top:10px">Verify and approve this item in <a href="#verification">Verification Studio</a> to enable scoring.</p>` : ""}
        ${r.scored && r.provenance && r.provenance.evidence ? `<h3 style="margin-top:14px">Exact source values</h3>${wrapTable(`<table>${r.provenance.evidence.map(e => `<tr><td>${esc(e.label)}</td><td><b>${esc(e.value)}</b></td></tr>`).join("")}</table>`)}` : ""}`;
    } catch (e) { $("#o").innerHTML = msg("err", e.message); }
    finally { btn.disabled = false; }
  };
};

// ---------------------------------------------------------------- 09 Benchmark Studio
PAGES.benchmark = async m => {
  const [items, ds] = await Promise.all([api("items?status=verified"), api("datasets")]);
  const st = S.status;
  const versions = ds.flatMap(d => d.versions.map(v => ({ ...v, text: `${d.dataset} / ${v.label} (${v.count} items)` })));
  const readyLive = readyLiveModels();
  const preferLive = Boolean(S.cfg && S.cfg.run_mode === "live" && readyLive.length);
  const defCc = (S.cfg && S.cfg.concurrency) || 2;
  const defTo = (S.cfg && S.cfg.timeout) || 30;

  m.innerHTML = renderChrome("Benchmark Studio", "Benchmark Studio", "Compare models on identical images and questions.", `<button type="button" class="btn" id="st" disabled>Start benchmark &nbsp;→</button>`) + `
  <div class="grid g-task">
    <div class="card">
      <h2>Run settings</h2>
      <label for="dv">Frozen dataset version (optional)</label>
      <select id="dv"><option value="">Use checked items (${items.length} verified)</option>${versions.map(v => `<option value="${v.id}">${esc(v.text)}</option>`).join("")}</select>
      <div class="split">
        <div><label for="bcat">Category</label><select id="bcat"><option value="">All</option><option>object counting</option><option>chart interpretation</option><option>spatial reasoning</option><option>text reading</option><option>interface states</option></select></div>
        <div><label for="bdif">Difficulty</label><select id="bdif"><option value="">All</option><option>easy</option><option>medium</option><option>hard</option></select></div>
      </div>
      <label>Models</label>
      ${st.models.map(x => {
        const checked = preferLive ? (x.id === readyLive[0].id) : (x.id === "atlas" || x.id === "nova");
        const disabled = x.live && !x.ready;
        return `<div class="row between" style="flex-wrap:nowrap;align-items:flex-start;margin:8px 0;gap:8px">
          <label class="inline" style="margin:0;align-items:flex-start;flex:1;min-width:0"><input type="checkbox" class="md" value="${x.id}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""} style="margin-top:3px"><span>${esc(x.label)}${x.live && x.ready ? `<div class="muted" style="font-size:12px">${esc(x.model)}</div>` : ""}</span></label>
          <span class="pill ${x.live ? (x.ready ? "live" : "bad") : "sim"}" style="flex:none">${x.live ? (x.ready ? "connected" : "not connected") : "simulated"}</span>
        </div>`;
      }).join("")}
      ${st.models.some(x => x.live && !x.ready) ? `<div class="muted" style="font-size:12px;margin-top:4px">Need a live API key? <a href="#settings">Configure in Settings</a>.</div>` : ""}
      <div class="split">
        <div><label for="cc">Concurrency</label><input id="cc" type="number" min="1" max="8" value="${defCc}"></div>
        <div><label for="to">Timeout (s)</label><input id="to" type="number" min="1" value="${defTo}"></div>
      </div>
      <label>Simulation options</label>
      <label class="inline"><input type="checkbox" id="flt"> Inject timeout on first item (simulated only)</label>
      <label class="inline"><input type="checkbox" id="sdd"> Seeded simulation for unseen tasks</label>
      <button type="button" class="btn sec full" id="pl" style="margin-top:14px">Recalculate plan</button>
    </div>
    <div class="grid">
      <div class="card grad-blue">
        <h2>Run summary</h2>
        <div id="plan"><div class="stat-hero">–</div><p style="margin:0">Select verified visuals and at least one model to plan evaluations.</p></div>
      </div>
      <div class="card">
        <div class="row between"><h2>Included visuals <span class="muted" id="sel-cnt" style="font-size:14px">(${items.length} of ${items.length} selected)</span></h2><a class="btn sec sm" href="#dataset-library">Inspect dataset</a></div>
        <div id="inc-list" style="max-height:290px;overflow:auto">
          ${items.length ? wrapTable(`<table><tr><th><input type="checkbox" id="all" checked aria-label="Select all"></th><th>Visual &amp; Question</th><th>Category</th></tr>${items.map(i => `<tr><td><input type="checkbox" class="it" value="${i.id}" checked></td><td><b>${esc(i.label)}</b><div class="muted" style="font-size:13px">${esc(i.question)}</div></td><td>${esc(i.category)}</td></tr>`).join("")}</table>`) : `<div class="empty">No verified items yet.<br><br><a class="btn sec sm" href="#dataset-library">Load Visual basics</a> <a class="btn sec sm" href="#verification">Verification Studio</a></div>`}
        </div>
        <div id="prog" style="margin-top:14px"></div>
      </div>
    </div>
  </div>`;

  const ids = () => [...document.querySelectorAll(".it:checked")].map(x => +x.value);
  const mds = () => [...document.querySelectorAll(".md:checked")].map(x => x.value);
  const syncCount = () => {
    const c = ids().length;
    if ($("#sel-cnt")) $("#sel-cnt").textContent = `(${c} of ${items.length} selected)`;
  };

  const nav = S.navId;
  let plan = null;
  const syncStartState = () => {
    if (S.navId !== nav || !$("#st")) return;
    const canStart = Boolean(plan && plan.planned_calls > 0 && (!plan.live_calls || ($("#cf") && $("#cf").checked)));
    $("#st").disabled = !canStart;
    if ($("#st-inline")) $("#st-inline").disabled = !canStart;
  };

  async function calcPlan() {
    if (S.navId !== nav || !$("#plan")) return;
    syncCount();
    const selModels = mds();
    if (!selModels.length) {
      plan = null;
      $("#plan").innerHTML = `<div class="stat-hero">0 evaluations</div><p class="muted" style="margin:0">Pick at least one model to calculate a benchmark plan.</p>`;
      syncStartState();
      return;
    }
    try {
      const prevConfirm = Boolean($("#cf") && $("#cf").checked);
      const nextPlan = await api("runs/plan", {
        item_ids: ids(), models: selModels,
        dataset_version_id: $("#dv").value || null,
        category: $("#bcat").value, difficulty: $("#bdif").value,
      });
      if (S.navId !== nav || !$("#plan")) return;
      plan = nextPlan;
      const liveText = plan.live_models.map(id => {
        const mod = st.models.find(x => x.id === id);
        return mod ? `${id} (${mod.model})` : id;
      }).join(", ");
      $("#plan").innerHTML = `
        <div class="stat-hero">${plan.planned_calls} evaluations</div>
        <p style="margin:4px 0">${plan.items.length} verified questions × ${plan.models.length} models · ${plan.live_calls} live billable requests (${plan.skipped_unverified.length} unverified skipped, ${plan.duplicates} duplicates removed)</p>
        ${plan.live_calls
          ? `<div class="msg info" style="margin:12px 0"><label class="inline" style="margin:0"><input type="checkbox" id="cf" ${prevConfirm ? "checked" : ""}> <b>Confirm ${plan.live_calls} live request${plan.live_calls === 1 ? "" : "s"}</b> to ${esc(liveText)} (may incur provider charges)</label></div>`
          : `<p class="muted" style="margin:6px 0 0">Offline simulation only — no live requests or charges.</p>`}
        <div class="row" style="margin-top:14px"><button type="button" class="btn white" id="st-inline" disabled>Start benchmark &nbsp;→</button></div>`;
      if ($("#cf")) $("#cf").onchange = syncStartState;
      if ($("#st-inline")) $("#st-inline").onclick = startBenchmark;
      syncStartState();
    } catch (e) {
      if (S.navId !== nav || !$("#plan")) return;
      plan = null;
      $("#plan").innerHTML = msg("err", e.message);
      syncStartState();
    }
  }

  let planTm = null;
  const schedulePlan = () => { clearTimeout(planTm); planTm = setTimeout(calcPlan, 80); };
  if ($("#all")) $("#all").onchange = e => { document.querySelectorAll(".it").forEach(c => { c.checked = e.target.checked; }); schedulePlan(); };
  document.querySelectorAll(".it, .md").forEach(el => { el.onchange = schedulePlan; });
  ["dv", "bcat", "bdif"].forEach(id => { $("#" + id).onchange = schedulePlan; });
  $("#pl").onclick = calcPlan;

  async function startBenchmark() {
    if (!plan || !plan.planned_calls) return;
    $("#st").disabled = true;
    if ($("#st-inline")) $("#st-inline").disabled = true;
    try {
      const faults = $("#flt").checked && plan && plan.items[0] ? { [plan.items[0].id]: "timeout" } : null;
      const r = await api("runs", {
        item_ids: ids(), models: mds(), label: "Benchmark " + new Date().toLocaleTimeString(),
        concurrency: +$("#cc").value, timeout: +$("#to").value,
        confirm_live: !!($("#cf") && $("#cf").checked),
        seed: $("#sdd").checked ? "1" : null, faults,
        dataset_version_id: $("#dv").value || null,
        category: $("#bcat").value, difficulty: $("#bdif").value,
      });
      S.run = r.id;
      localStorage.setItem("vb.run", r.id);
      watch(r.id);
    } catch (e) {
      $("#prog").innerHTML = msg("err", e.message);
      syncStartState();
    }
  }
  $("#st").onclick = startBenchmark;

  function watch(id) {
    clearInterval(S.timer);
    const tick = async () => {
      if (S.navId !== nav || !$("#prog")) return clearInterval(S.timer);
      const r = await api("runs/" + id);
      if (S.navId !== nav || !$("#prog")) return clearInterval(S.timer);
      const hasIssues = Object.values(r.summaries || {}).some(s => (s.timeouts || 0) + (s.provider_errors || 0) > 0);
      $("#prog").innerHTML = `<div class="row between"><span><b>#${r.id} ${esc(r.label)}</b> ${runModeBadge(r)}</span><span><span class="pill ${r.status === "finished" ? "ok" : r.status === "cancelled" ? "bad" : "live"}">${esc(r.status)}</span> &nbsp; ${r.done}/${r.planned}</span></div>
        <div class="bar" style="margin:10px 0"><i style="width:${r.planned ? r.done / r.planned * 100 : 0}%"></i></div>
        ${r.status === "running"
          ? `<button type="button" class="btn bad sm" id="cx">Cancel run</button>`
          : `<div class="row"><a class="btn sec sm" href="#comparison">Model Comparison</a><a class="btn sec sm" href="#failures">Failure Analysis</a><a class="btn sec sm" href="#history">Test History</a>${hasIssues ? `<span class="muted" style="font-size:12px">Some requests timed out or errored — retry in Test History.</span>` : ""}</div>`}
        ${summaryTable(r)}`;
      if ($("#cx")) $("#cx").onclick = () => {
        $("#cx").disabled = true;
        $("#cx").textContent = "Cancelling…";
        api(`runs/${id}/cancel`, {}).then(() => tick()).catch(fail);
      };
      if (r.status !== "running") clearInterval(S.timer);
    };
    tick();
    S.timer = setInterval(() => tick().catch(() => 0), 700);
  }
  calcPlan();
  if (S.run) { api("runs/" + S.run).then(r => { if (r && S.navId === nav) watch(S.run); }).catch(() => 0); }
};

function summaryTable(r) {
  return wrapTable(`<table style="margin-top:12px"><tr><th>Model</th><th>Correct / Done</th><th>Accuracy</th><th>Coverage</th><th>Invalid</th><th>Timeouts</th><th>Errors</th><th>MAE (n)</th><th>Mean ms</th></tr>` +
    r.models.map(mm => {
      const s = r.summaries[mm];
      const mPill = s.simulated === true ? ' <span class="pill sim">sim</span>' : s.simulated === false ? ' <span class="pill live">live</span>' : "";
      return `<tr><td><b>${esc(mm)}</b>${mPill}</td><td>${s.correct} / ${s.completed} (of ${s.planned})</td><td>${s.accuracy == null ? "no score" : pct(s.accuracy)}</td><td>${pct(s.coverage)}</td><td>${s.invalid}</td><td>${s.timeouts}</td><td>${s.provider_errors}</td><td>${s.mae == null ? "–" : s.mae.toFixed(2) + " (" + s.mae_n + ")"}</td><td>${s.mean_latency_ms == null ? "–" : Math.round(s.mean_latency_ms)}</td></tr>`;
    }).join("") + `</table>`);
}

async function pickRun(m, routeLabel, title, sub, ctaHtml, render) {
  const runs = await api("runs");
  m.innerHTML = renderChrome(routeLabel, title, sub, ctaHtml);
  if (!runs.length) return (m.innerHTML += `<div class="card"><div class="empty">No runs yet. Start one in <a href="#benchmark">Benchmark Studio</a>.</div></div>`);
  if (!runs.find(r => r.id === S.run)) S.run = runs[0].id;
  const curRun = runs.find(r => r.id === S.run) || runs[0];
  m.innerHTML += `<div class="card" style="margin-bottom:20px"><div class="row between" style="margin-bottom:8px"><label for="rn" style="margin:0">Saved run</label><span id="rn-badge">${curRun.simulated ? '<span class="pill sim">Simulated · excluded from live</span>' : '<span class="pill live">Live</span>'}</span></div><select id="rn">${runs.map(r => `<option value="${r.id}" ${r.id === S.run ? "selected" : ""}>#${r.id} ${esc(r.label)} (${r.simulated ? "Simulated" : "Live"}, ${r.status})</option>`).join("")}</select></div><div id="body"></div>`;
  $("#rn").onchange = () => {
    S.run = +$("#rn").value;
    localStorage.setItem("vb.run", S.run);
    const chosen = runs.find(r => r.id === S.run);
    if (chosen && $("#rn-badge")) $("#rn-badge").innerHTML = chosen.simulated ? '<span class="pill sim">Simulated · excluded from live</span>' : '<span class="pill live">Live</span>';
    render($("#body"), S.run);
  };
  render($("#body"), S.run);
}

// ---------------------------------------------------------------- 10 Model Comparison
PAGES.comparison = m => pickRun(
  m, "Model Comparison", "Model Comparison",
  "Matched tasks only: only questions both models completed are compared.",
  `<a class="btn" href="#failures">Review errors &nbsp;→</a>`,
  async (b, id) => {
    const r = await api("runs/" + id);
    if (r.models.length < 2) return (b.innerHTML = `<div class="card"><div class="empty">This run has one model. Select two models in Benchmark Studio to compare.</div></div>`);
    b.innerHTML = `
      <div class="card" style="margin-bottom:20px">
        <div class="split">
          <div><label for="ma" style="margin-top:0">Model A</label><select id="ma">${r.models.map(x => `<option>${esc(x)}</option>`).join("")}</select></div>
          <div><label for="mb" style="margin-top:0">Model B</label><select id="mb">${r.models.map((x, i) => `<option ${i === 1 ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
        </div>
      </div>
      <div id="cmp-body"></div>`;
    const load = async () => {
      try {
        const a = $("#ma").value, bb = $("#mb").value;
        if (a === bb) return ($("#cmp-body").innerHTML = msg("warn", "Pick two different models."));
        const c = await api(`runs/${id}/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(bb)}`);
        const sa = r.summaries[a], sb = r.summaries[bb];
        const vtypes = Object.entries(c.by_visual_type || {});
        $("#cmp-body").innerHTML = `
          <div class="grid g2">
            <div class="card grad-blue">
              <div class="row between"><h2>${esc(a)}</h2>${r.simulated ? '<span class="pill sim">Simulated</span>' : '<span class="pill live">Live</span>'}</div>
              <div class="stat-hero">${pct(c[a])}</div>
              <p style="margin:0">${sa.correct} of ${c.matched} matched correct · Coverage ${pct(sa.coverage)} · Mean ${sa.mean_latency_ms ? Math.round(sa.mean_latency_ms) + " ms" : "–"}</p>
            </div>
            <div class="card grad-peach">
              <div class="row between"><h2>${esc(bb)}</h2>${r.simulated ? '<span class="pill sim">Simulated</span>' : '<span class="pill live">Live</span>'}</div>
              <div class="stat-hero">${pct(c[bb])}</div>
              <p style="margin:0">${sb.correct} of ${c.matched} matched correct · Coverage ${pct(sb.coverage)} · Mean ${sb.mean_latency_ms ? Math.round(sb.mean_latency_ms) + " ms" : "–"}</p>
            </div>
          </div>
          <div class="card" style="margin-top:20px">
            <div class="row between"><h2>Accuracy by visual type</h2><span class="muted">${c.matched} matched (${c.excluded} excluded)</span></div>
            ${vtypes.map(([vt, v]) => `
              <div style="margin:16px 0">
                <div class="row between" style="margin-bottom:6px"><b>${esc(vt)} &nbsp;/&nbsp; ${v.count}</b><span class="muted">${esc(a)} ${pct(v[a])} · ${esc(bb)} ${pct(v[bb])}</span></div>
                <div class="bar" style="margin-bottom:6px"><i style="width:${Math.round((v[a] || 0) * 100)}%"></i></div>
                <div class="bar"><i class="purple" style="width:${Math.round((v[bb] || 0) * 100)}%"></i></div>
              </div>`).join("") || `<p class="muted">No matched tasks completed by both models yet.</p>`}
            <p class="muted" style="font-size:13px;margin-top:14px">Sample size n = ${c.matched}. ${c.matched < 30 ? "Small samples check the workflow and cannot establish a reliable general ranking." : ""}</p>
          </div>
          <div class="card" style="margin-top:20px">
            <h2>Tasks where they differ (${c.differences.length})</h2>
            ${wrapTable(`<table><tr><th>Question</th><th>Key</th><th>${esc(a)}</th><th>${esc(bb)}</th></tr>
            ${c.differences.map(d => `<tr><td>${esc(d.question)}</td><td><b>${esc(d.expected)}</b></td><td>${esc(d[a])} <span class="pill ${d[a + "_verdict"] === "correct" ? "ok" : "bad"}">${d[a + "_verdict"]}</span></td><td>${esc(d[bb])} <span class="pill ${d[bb + "_verdict"] === "correct" ? "ok" : "bad"}">${d[bb + "_verdict"]}</span></td></tr>`).join("") || '<tr><td colspan="4" class="muted">No differences on matched tasks.</td></tr>'}</table>`)}
          </div>`;
      } catch (e) { $("#cmp-body").innerHTML = msg("err", e.message); }
    };
    $("#ma").onchange = $("#mb").onchange = load;
    load();
  }
);

// ---------------------------------------------------------------- 11 Failure Analysis
PAGES.failures = m => pickRun(
  m, "Failure Analysis", "Failure Analysis",
  "Inspect incorrect responses against the original image and the verified source. Only observed differences are shown.",
  `<a class="btn" href="#playground" id="top-retest">Retest in Playground</a>`,
  async (b, id) => {
    const f = await api(`runs/${id}/failures`);
    const allCases = f.groups.flatMap(g => g.cases);
    if (!allCases.length && !f.technical.length) {
      return (b.innerHTML = `<div class="card"><div class="empty">No failures or technical errors in this run.</div></div>`);
    }
    let idx = 0;
    b.innerHTML = `
      <div class="grid g-fail">
        <div class="card tight">
          <h2>Errors · ${allCases.length}</h2>
          <div id="flist"></div>
          ${f.technical.length ? `<h3>Technical (${f.technical.length})</h3>${f.technical.map(t => `<div class="msg warn">#${t.item_id} ${esc(t.model)}: ${esc(t.status)} — ${esc(t.error)}</div>`).join("")}` : ""}
        </div>
        <div class="grid" id="fev"></div>
      </div>`;

    function showCase(i) {
      idx = i;
      $("#flist").innerHTML = allCases.map((c, j) => `
        <button type="button" class="fail-item ${j === idx ? "on" : ""}" data-fi="${j}">
          <b>${esc(c.model)} / ${esc(c.visual_label)}</b>
          <div class="muted" style="font-size:13px">${esc(c.short_diff)}</div>
        </button>`).join("");
      document.querySelectorAll("[data-fi]").forEach(btn => btn.onclick = () => showCase(+btn.dataset.fi));

      const c = allCases[idx];
      if (!c) return ($("#fev").innerHTML = `<div class="card"><div class="empty">Only technical errors occurred in this run.</div></div>`);
      if ($("#top-retest")) $("#top-retest").onclick = () => select(c.item_id);
      const srcHref = c.kind === "chart" ? "#chart-builder" : c.kind === "scene" ? "#task-factory" : c.kind === "upload" ? "#image-studio" : "#verification";
      $("#fev").innerHTML = `
        <div class="card">
          <div class="muted" style="font-size:13px">${esc(c.dataset)} · ${esc(c.category)} · ${esc(c.model)}</div>
          <h2 style="margin:6px 0 16px">${esc(c.question)}</h2>
          <div class="split">
            <div class="canvasbox"><img src="${c.image_url}" alt="Original visual"></div>
            <div class="inner-box grad-peach">
              <div class="muted" style="font-size:13px">Incorrect response</div>
              <div style="font-size:30px;font-weight:500;margin:6px 0">${esc(c.response)}</div>
              <div class="divider" style="background:rgba(24,38,55,.1)"></div>
              <div class="muted" style="font-size:13px">Verified answer</div>
              <div style="font-size:30px;font-weight:500;margin:6px 0">${esc(c.expected)}</div>
              <p style="font-size:13px;margin:10px 0 0">Observed difference: <b>${esc(c.difference)}</b></p>
            </div>
          </div>
        </div>
        <div class="card">
          <div class="row between">
            <div>
              <h2>Source data</h2>
              ${c.source_rows.length ? `<div class="row">${c.source_rows.map(r => `<span class="pill">${esc(r.label)}: <b>${esc(r.value)}</b></span>`).join("")}</div>` : `<p class="muted" style="margin:0">${esc(c.rule || "Human-reviewed visual source")}</p>`}
            </div>
            <div class="row">
              <a class="btn sec" id="vsrc" href="${srcHref}">View source</a>
              <a class="btn" id="retest-btn" href="#playground">Retest in Playground</a>
            </div>
          </div>
        </div>`;
      $("#vsrc").onclick = () => select(c.item_id);
      $("#retest-btn").onclick = () => select(c.item_id);
    }
    showCase(0);
  }
);

// ---------------------------------------------------------------- 12 Test History
PAGES.history = async m => {
  const runs = await api("runs");
  m.innerHTML = renderChrome("Test History", "Test History", "Reopen a saved run and inspect the exact visual set and answers used. Past runs are immutable.", `<a class="btn" href="#benchmark">New benchmark &nbsp;+</a>`) + `
  <div class="card" style="margin-bottom:20px">
    <div class="split">
      <div><label for="hm" style="margin-top:0">Model filter</label><select id="hm"><option value="">All models</option><option>atlas</option><option>nova</option><option>gemini</option><option>openai</option></select></div>
      <div><label for="hmode" style="margin-top:0">Run mode</label><select id="hmode"><option value="">All modes</option><option value="sim">Simulated</option><option value="live">Live</option></select></div>
    </div>
  </div>
  <div class="card">
    <div class="row between" style="margin-bottom:12px"><h2>Saved runs</h2><a class="btn sec" href="#comparison">Open latest comparison</a></div>
    <div id="htbl"></div>
  </div>
  <div id="d" style="margin-top:20px"></div>`;

  function draw() {
    const mf = $("#hm").value, md = $("#hmode").value;
    const filtered = runs.filter(r => (!mf || r.models.includes(mf)) && (!md || (md === "sim" ? r.simulated : !r.simulated)));
    $("#htbl").innerHTML = filtered.length ? wrapTable(`
      <table><tr><th>#</th><th>Run / Dataset</th><th>Mode</th><th>Status</th><th>Done</th><th>Models</th><th>Actions</th></tr>
      ${filtered.map(r => {
        const canRetry = r.status !== "running" && Object.values(r.model_stats || {}).some(s => s.completed < s.planned);
        return `<tr>
          <td>#${r.id}</td>
          <td><b>${esc(r.label)}</b><div class="muted" style="font-size:12px">${esc(r.dataset)}</div></td>
          <td>${r.simulated ? '<span class="pill sim">Simulated</span>' : '<span class="pill live">Live</span>'}</td>
          <td>${esc(r.status)}</td>
          <td>${r.done}/${r.planned}</td>
          <td>${esc(r.models.join(", "))}</td>
          <td class="row">
            <a class="btn sec sm" href="/api/runs/${r.id}/csv">CSV</a>
            <a class="btn sec sm" href="/api/runs/${r.id}/json">JSON</a>
            <button type="button" class="btn sec sm" data-o="${r.id}">Open</button>
            ${canRetry ? `<button type="button" class="btn sec sm" data-r="${r.id}">Retry failed</button>` : ""}
          </td>
        </tr>`;
      }).join("")}</table>`) : `<div class="empty">No matching runs found.</div>`;

    document.querySelectorAll("[data-o]").forEach(b => b.onclick = async () => {
      try {
        const r = await api("runs/" + b.dataset.o);
        S.run = r.id;
        localStorage.setItem("vb.run", r.id);
        $("#d").innerHTML = `<div class="card"><div class="row between"><h2>#${r.id} ${esc(r.label)} ${r.simulated ? '<span class="pill sim">Simulated</span>' : '<span class="pill live">Live</span>'}</h2><div class="row"><a class="btn sec sm" href="#comparison">Compare</a><a class="btn sec sm" href="#failures">Failures</a><a class="btn sec sm" href="/api/runs/${r.id}/csv">CSV</a><a class="btn sec sm" href="/api/runs/${r.id}/json">JSON</a></div></div>${summaryTable(r)}</div>`;
      } catch (e) { fail(e); }
    });
    document.querySelectorAll("[data-r]").forEach(b => b.onclick = async () => {
      try { const r = await api(`runs/${b.dataset.r}/retry`, {}); toast("Started retry run #" + r.id); setTimeout(go, 900); }
      catch (e) { fail(e); }
    });
  }
  $("#hm").onchange = $("#hmode").onchange = draw;
  draw();
};

// ---------------------------------------------------------------- 13 Visual Stress Lab
PAGES.stress = async m => {
  const it = await selectedItem();
  const st = S.status;
  m.innerHTML = renderChrome("Visual Stress Lab", "Visual Stress Lab", "Change one property at a time while keeping the objects and question fixed.", `<a class="btn" href="#comparison">Run comparison &nbsp;→</a>`);
  if (!it) return (m.innerHTML += needSel());

  const defModel = defaultModelId(S.playModel);
  const R = { contrast: [0.1, 1, 0.05, 0.4], brightness: [-120, 120, 5, 30], blur: [0, 6, 1, 2], noise: [0, 80, 2, 20] };
  m.innerHTML += `
  <div class="grid g2">
    <div class="card"><div class="row between"><h2>Original</h2><span class="muted">100%</span></div>${imgBox(it.id)}</div>
    <div class="card"><div class="row between"><h2 id="alt-h">Altered</h2><span class="muted" id="av"></span></div><div class="canvasbox" id="alt"><div class="empty">Adjust slider to preview transformation</div></div></div>
  </div>
  <div class="card" style="margin-top:20px">
    <div class="row between"><h3>${esc(it.question || "Transformation")}</h3><span class="pill">Overlays excluded from model input</span></div>
    <div class="split">
      <div><label for="v">Property (one variable at a time)</label><select id="v">${Object.keys(R).map(k => `<option value="${k}">${k[0].toUpperCase() + k.slice(1)}</option>`).join("")}</select></div>
      <div><label for="am">Amount</label><input id="am" type="range"></div>
    </div>
    <div class="row" style="margin-top:16px">
      <button type="button" class="btn sec" id="rs">Reset</button>
      <button type="button" class="btn sec" id="chk">Check visibility</button>
      <select id="md" aria-label="Model" style="width:240px">${st.models.map(x => `<option value="${x.id}" ${x.id === defModel ? "selected" : ""}>${esc(modelOptionText(x))}</option>`).join("")}</select>
      <label class="inline" id="st-sd-wrap" style="margin:0"><input type="checkbox" id="st-sd"> Seeded sim</label>
      <button type="button" class="btn" id="sc">Score original vs altered</button>
    </div>
    <div id="o"></div>
  </div>`;

  const syncStressSeed = () => {
    const info = st.models.find(x => x.id === $("#md").value);
    $("#st-sd-wrap").hidden = Boolean(info && info.live);
  };
  $("#md").onchange = syncStressSeed;
  syncStressSeed();

  const nav = S.navId;
  const set = () => {
    const key = $("#v").value || "contrast";
    const r = R[key] || R.contrast;
    const a = $("#am");
    a.min = r[0]; a.max = r[1]; a.step = r[2]; a.value = r[3];
    $("#av").textContent = String(r[3]);
    $("#alt-h").textContent = "Altered (" + key + ")";
  };
  async function prev() {
    if (S.navId !== nav || !$("#o") || !$("#alt")) return;
    $("#o").innerHTML = `<p class="muted"><span class="spinner"></span> Rendering preview…</p>`;
    try {
      const r = await api(`items/${it.id}/stress`, { variable: $("#v").value, amount: +$("#am").value });
      if (S.navId !== nav || !$("#o") || !$("#alt")) return;
      $("#alt").innerHTML = `<img src="data:image/png;base64,${r.alt_b64}" alt="Altered visual">`;
      $("#o").innerHTML = r.legible ? msg("ok", "Still legible; expected answer unchanged.") : msg("warn", "Flagged illegible or answer changed: " + r.notes.join(" "));
    } catch (e) {
      if (S.navId === nav && $("#o")) $("#o").innerHTML = msg("err", e.message);
    }
  }
  set();
  $("#v").onchange = () => { set(); prev(); };
  let tm;
  $("#am").oninput = () => { $("#av").textContent = $("#am").value; clearTimeout(tm); tm = setTimeout(prev, 260); };
  $("#rs").onclick = () => { set(); $("#alt").innerHTML = `<div class="empty">Reset to original.</div>`; $("#o").innerHTML = ""; };
  $("#chk").onclick = prev;
  $("#sc").onclick = async () => {
    const btn = $("#sc");
    btn.disabled = true;
    const info = st.models.find(x => x.id === $("#md").value);
    $("#o").innerHTML = `<p class="muted"><span class="spinner"></span> Scoring original vs altered with ${esc(info ? info.model : $("#md").value)}…</p>`;
    try {
      const seed = (info && info.live) || !$("#st-sd").checked ? null : "1";
      const r = await api(`items/${it.id}/stress`, { variable: $("#v").value, amount: +$("#am").value, score: true, model: $("#md").value, seed });
      if (S.navId !== nav || !$("#o")) return;
      $("#o").innerHTML = ["original", "altered"].map(k => {
        if (r[k].error) return msg("err", `${k}: ${r[k].error}`);
        const p = r[k].simulated ? '<span class="pill sim">Simulated</span>' : '<span class="pill live">Live</span>';
        return `<p><b>${k}</b>: ${esc(r[k].raw)} → <span class="pill ${r[k].verdict === "correct" ? "ok" : "bad"}">${r[k].verdict}</span> ${p}</p>`;
      }).join("");
    } catch (e) {
      if (S.navId === nav && $("#o")) $("#o").innerHTML = msg("err", e.message);
    } finally {
      if (S.navId === nav && btn) btn.disabled = false;
    }
  };
  prev();
};

// ---------------------------------------------------------------- 14 Human vs AI
PAGES["human-vs-ai"] = async m => {
  const items = await api("items?status=verified");
  const st = S.status;
  m.innerHTML = renderChrome("Human vs AI", "Human vs AI", "Try the same questions as a vision model. Answers stay hidden until you lock yours.", `<a class="btn" href="#overview" id="endc">End challenge</a>`) + `<div id="box"></div>`;
  const box = $("#box");

  function setup() {
    clearInterval(S.timer);
    const defModel = defaultModelId(S.playModel);
    box.innerHTML = items.length ? `
      <div class="card">
        <h2>Start challenge</h2>
        <label for="md">Opponent</label>
        <select id="md"><option value="human-only">Human only (no model)</option>${st.models.map(x => `<option value="${x.id}" ${x.id === defModel ? "selected" : ""}>${esc(modelOptionText(x))}</option>`).join("")}</select>
        <div id="hva-sd-wrap"><label class="inline" style="margin-top:10px"><input type="checkbox" id="sd"> Allow seeded simulation for unseen tasks</label></div>
        <p style="margin-top:16px"><button type="button" class="btn" id="go">Start ${items.length}-question challenge</button></p>
        <div id="e"></div>
      </div>` : `<div class="card"><div class="empty">No verified questions yet. Import or approve questions first.</div></div>`;
    const syncHvaSd = () => {
      if (!$("#md")) return;
      const val = $("#md").value;
      const info = st.models.find(x => x.id === val);
      $("#hva-sd-wrap").hidden = val === "human-only" || Boolean(info && info.live);
    };
    if ($("#md")) { $("#md").onchange = syncHvaSd; syncHvaSd(); }
    if ($("#go")) $("#go").onclick = async () => {
      const btn = $("#go");
      btn.disabled = true;
      try {
        const val = $("#md").value;
        const info = st.models.find(x => x.id === val);
        const seed = val === "human-only" || (info && info.live) || !$("#sd").checked ? null : "1";
        const r = await api("hva", { item_ids: items.map(i => i.id), model: val, seed });
        play(r.id);
      } catch (e) { $("#e").innerHTML = msg("err", e.message); btn.disabled = false; }
    };
  }

  async function play(id) {
    clearInterval(S.timer);
    const s = await api("hva/" + id);
    if (s.done) {
      box.innerHTML = `
        <div class="grid g2">
          <div class="card grad-mint"><div class="stat-hero">${s.human_score}/${s.total}</div><p>You</p></div>
          <div class="card grad-peach"><div class="stat-hero">${s.model === "human-only" ? "–" : s.model_score + "/" + s.total}</div><p>${esc(s.model)}</p></div>
        </div>
        <div class="card" style="margin-top:20px">
          <h2>Replay</h2>
          ${wrapTable(`<table><tr><th>Question</th><th>Key</th><th>You</th><th>Model</th></tr>
          ${s.answers.map(a => `<tr><td>${esc(a.question || "#" + a.item_id)}</td><td><b>${esc(a.expected)}</b></td><td>${esc(a.human)} ${a.human_correct ? "✅" : "❌"}</td><td>${esc(a.model_raw ?? a.model_error ?? "–")} ${a.model_raw ? (a.model_correct ? "✅" : "❌") : ""}</td></tr>`).join("")}</table>`)}
          <button type="button" class="btn" id="again" style="margin-top:16px">Play again</button>
        </div>`;
      return ($("#again").onclick = setup);
    }

    const fmtSec = sec => `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;
    const qStart = Date.now();
    const progPct = Math.round(((s.idx + 1) / s.total) * 100);
    const isCount = s.current.answer_format === "number" && /how many/i.test(s.current.question);
    const quickChoices = s.current.answer_format === "multiple_choice" && (s.current.choices || []).length
      ? s.current.choices
      : s.current.answer_format === "yes_no"
        ? ["Yes", "No"]
        : isCount
          ? [1, 2, 3, 4]
          : [];

    box.innerHTML = `
      <div class="card grad-blue" style="margin-bottom:20px;padding:22px 28px">
        <div class="row between" style="margin-bottom:12px"><h2>Question ${s.idx + 1} of ${s.total}</h2><span id="hva-tm" style="font-size:24px;font-weight:400">00:00</span></div>
        <div class="bar" style="background:rgba(255,255,255,.8);height:10px"><i style="width:${progPct}%"></i></div>
      </div>
      <div class="grid g21">
        <div class="card">${imgBox(s.current.item_id)}</div>
        <div class="card">
          <div class="muted" style="font-size:13px">${esc(s.current.dataset)} · ${esc(s.current.label)}</div>
          <h2 style="margin:8px 0 18px">${esc(s.current.question)}</h2>
          ${s.locked ? `
            ${msg("info", "Your answer is locked. Reveal to see both answers.")}
            <button type="button" class="btn full" id="rv">Reveal comparison</button>
          ` : `
            ${quickChoices.length ? `<div class="choice-grid">${quickChoices.map(n => `<button type="button" class="choice-btn" data-num="${esc(n)}">${esc(n)}</button>`).join("")}</div>` : ""}
            <label for="ans">Your answer</label><input id="ans" placeholder="Type answer">
            <button type="button" class="btn full" id="lk" style="margin-top:16px">Submit answer</button>
          `}
          <div id="e"></div>
          <div id="rev"></div>
        </div>
      </div>`;

    S.timer = setInterval(() => {
      const el = $("#hva-tm");
      if (el) el.textContent = fmtSec(Math.floor((Date.now() - qStart) / 1000));
    }, 1000);
    document.querySelectorAll("[data-num]").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll("[data-num]").forEach(x => x.classList.remove("on"));
        btn.classList.add("on");
        $("#ans").value = btn.dataset.num;
      };
    });
    if ($("#lk")) {
      const submitAns = async () => {
        const btn = $("#lk");
        btn.disabled = true;
        try { await api(`hva/${id}/answer`, { answer: $("#ans").value }); play(id); }
        catch (e) { $("#e").innerHTML = msg("err", e.message); btn.disabled = false; }
      };
      $("#lk").onclick = submitAns;
      $("#ans").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); submitAns(); } };
    }
    if ($("#rv")) $("#rv").onclick = async () => {
      const btn = $("#rv");
      btn.disabled = true;
      try {
        const r = await api(`hva/${id}/reveal`, {});
        const a = r.reveal;
        $("#rev").innerHTML = msg(a.human_correct ? "ok" : "warn", `Key: ${a.expected}. You: ${a.human}. ${s.model === "human-only" ? "" : "Model: " + (a.model_raw ?? a.model_error)}`) +
          `<button type="button" class="btn sec full" id="nx" style="margin-top:10px">${r.finished ? "See final score" : "Next question →"}</button>`;
        $("#nx").onclick = () => play(id);
      } catch (e) { $("#e").innerHTML = msg("err", e.message); btn.disabled = false; }
    };
  }
  setup();
};

// ---------------------------------------------------------------- 15 Settings
PAGES.settings = async m => {
  const [st, cfg] = await Promise.all([api("status"), api("settings")]);
  m.innerHTML = renderChrome("Settings", "Settings", "Choose a run mode and manage evaluation preferences. API keys stay in server environment variables.", `<button type="button" class="btn" id="svs">Save changes</button>`) + `
  <div class="card" style="margin-bottom:20px">
    <h2>Model connections</h2>
    <p class="muted">Simulated mode runs offline. Live models read <span class="mono">GEMINI_API_KEY</span> and <span class="mono">OPENAI_API_KEY</span> from <span class="mono">app/.env</span> on the server.</p>
    ${st.models.filter(x => x.live).map(x => `
      <div class="divider"></div>
      <div class="row between">
        <div>
          <h3 style="margin:0 0 4px">${esc(x.label)}</h3>
          <span class="pill ${x.ready ? "live" : "bad"}">${x.ready ? "Connected" : "Not connected"}</span>
          <span class="muted" style="font-size:13px;margin-left:8px">${esc(x.detail)}</span>
        </div>
        <div class="row">
          <select class="mdl-sel" data-p="${x.id}" aria-label="${esc(x.label)} model ID" style="width:min(220px,100%)">${(x.supported_models || [x.model]).map(mid => `<option value="${esc(mid)}" ${mid === x.model ? "selected" : ""}>${esc(mid)}</option>`).join("")}</select>
          <button type="button" class="btn sec sm test-p" data-p="${x.id}">Test connection</button>
          <a class="btn sec sm" href="#docs">Setup guide</a>
        </div>
      </div>
      <div id="tp-${x.id}"></div>`).join("")}
  </div>
  <div class="card">
    <h2>Test defaults</h2>
    <div class="split">
      <div><label for="s-mode">Run mode</label><select id="s-mode"><option value="simulated" ${cfg.run_mode === "simulated" ? "selected" : ""}>Simulated</option><option value="live" ${cfg.run_mode === "live" ? "selected" : ""}>Live (when connected)</option></select></div>
      <div><label for="s-diff">Default difficulty</label><select id="s-diff"><option value="easy" ${cfg.default_difficulty === "easy" ? "selected" : ""}>Easy</option><option value="medium" ${cfg.default_difficulty === "medium" ? "selected" : ""}>Medium</option><option value="hard" ${cfg.default_difficulty === "hard" ? "selected" : ""}>Hard</option></select></div>
      <div><label for="s-cc">Default concurrency</label><input id="s-cc" type="number" min="1" max="8" value="${cfg.concurrency}"></div>
      <div><label for="s-to">Timeout (s)</label><input id="s-to" type="number" min="1" value="${cfg.timeout}"></div>
      <div><label for="s-tpb">Tasks per benchmark</label><input id="s-tpb" type="number" min="1" max="100" value="${cfg.tasks_per_benchmark}"></div>
      <div><label for="s-exp">Export format</label><select id="s-exp"><option ${cfg.export_format === "CSV" ? "selected" : ""}>CSV</option><option ${cfg.export_format === "JSON" ? "selected" : ""}>JSON</option></select></div>
    </div>
  </div>`;

  document.querySelectorAll(".test-p").forEach(btn => {
    btn.onclick = async () => {
      const p = btn.dataset.p;
      const sel = document.querySelector(`.mdl-sel[data-p="${p}"]`);
      btn.disabled = true;
      $("#tp-" + p).innerHTML = `<p class="muted"><span class="spinner"></span> Testing ${esc(sel ? sel.value : p)}…</p>`;
      try {
        if (sel) await api("settings", { key: p + "_model", value: sel.value });
        const r = await api(`providers/${p}/test`, {});
        S.status = await api("status");
        const badgeEl = document.querySelector(".ws-badge");
        if (badgeEl) {
          const readyLive = readyLiveModels();
          badgeEl.className = "ws-badge" + (readyLive.length ? " live" : "");
          badgeEl.textContent = readyLive.length
            ? "Live: " + readyLive.map(m => `${m.id === "gemini" ? "Gemini" : m.id === "openai" ? "OpenAI" : m.label} (${m.model})`).join(" · ")
            : "Simulated mode";
        }
        $("#tp-" + p).innerHTML = msg(r.ok ? "ok" : "err", r.message);
      } catch (e) { $("#tp-" + p).innerHTML = msg("err", e.message); }
      finally { btn.disabled = false; }
    };
  });

  $("#svs").onclick = async () => {
    const btn = $("#svs");
    btn.disabled = true;
    try {
      const clamp = (v, lo, hi, d) => {
        const n = Math.round(Number(v));
        return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : d;
      };
      const settings = {
        run_mode: $("#s-mode").value,
        default_difficulty: $("#s-diff").value,
        concurrency: clamp($("#s-cc").value, 1, 8, 2),
        timeout: clamp($("#s-to").value, 1, 300, 30),
        tasks_per_benchmark: clamp($("#s-tpb").value, 1, 100, 8),
        export_format: $("#s-exp").value,
      };
      document.querySelectorAll(".mdl-sel").forEach(sel => { settings[sel.dataset.p + "_model"] = sel.value; });
      await api("settings", { settings });
      toast("Settings saved.");
      go();
    } catch (e) { fail(e); btn.disabled = false; }
  };
};

// ---------------------------------------------------------------- 16 Documentation
PAGES.docs = async m => {
  const guides = [
    { id: "chart", title: "Test a chart", sub: "Use the five-row orders dataset to check a close comparison.", cta: ["Open Chart Builder →", "#chart-builder"],
      steps: [
        ["Import the source", "Choose B2.csv in Chart Builder. Set Month as the horizontal axis and Orders as the value, then choose a line graph."],
        ["Verify the answer", "Ask which month had the most orders. Confirm that May has 75 and March has 74. Approve May as the unique highest value."],
        ["Evaluate the response", "In Playground, select Atlas or live Gemini and run the question. A response of March is incorrect. Inspect the original visual and source values in Failure Analysis."],
      ]},
    { id: "image", title: "Label an image", sub: "Draw and label regions on uploaded PNG, JPEG or WebP photos.", cta: ["Open Image Studio →", "#image-studio"],
      steps: [
        ["Upload locally", "Drag and drop an image in Image Studio. Files stay on this machine until an authorised live run starts."],
        ["Mark evidence", "Draw rectangles in pixel coordinates and label them (e.g. blue circle). These labels are for reviewers only."],
        ["Resolve answer", "Count reviewed labelled regions or enter a human-verified answer before sending to Verification Studio."],
      ]},
    { id: "scene", title: "Generate a scene", sub: "Create repeatable shapes and spatial tasks from a seed.", cta: ["Open Task Factory →", "#task-factory"],
      steps: [
        ["Choose seed and palette", "Pick a seed (such as 0482), difficulty, object count and palette colours."],
        ["Pre-compute truth", "Count, colour and spatial position answers are computed from the scene before rendering."],
        ["Independent recount", "Rendered pixels are recounted independently by connected components."],
      ]},
    { id: "verify", title: "Verify answers", sub: "Ensure deterministic ground truth before scoring any model.", cta: ["Open Verification Studio →", "#verification"],
      steps: [
        ["Run checks", "Verification recomputes the answer from source data and again from the rendered image pixels."],
        ["Approve revision", "Approvals tie to the current image hash and revision. Any edit invalidates earlier approval."],
        ["Never model-graded", "All scoring uses exact normalised matching, declared units and tolerances—never another AI model."],
      ]},
    { id: "compare", title: "Compare models", sub: "Measure matched tasks honestly without mixing simulated runs into live metrics.", cta: ["Open Model Comparison →", "#comparison"],
      steps: [
        ["Freeze a version", "Save a verified dataset version in Dataset Library before running Benchmark Studio."],
        ["Matched tasks only", "Model Comparison evaluates only tasks completed by both models, showing timeouts and errors separately."],
        ["Audit failures", "Failure Analysis groups wrong answers strictly by observed numeric or label differences."],
      ]},
    { id: "connect", title: "Connect a model", sub: "Configure Gemini and OpenAI keys safely on the server.", cta: ["Open Settings →", "#settings"],
      steps: [
        ["Copy .env.example", "Copy app/.env.example to app/.env and add GEMINI_API_KEY and/or OPENAI_API_KEY."],
        ["Select model & test", `Restart python3 app/server.py, choose your Gemini model (${(((S.status && S.status.models || []).find(x => x.id === "gemini") || {}).supported_models || ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.1-flash-lite"]).join(", ")}) in Settings, and click Test connection.`],
        ["Verify payload boundary", "Providers receive only stripped image pixels, the question and a one-line output instruction."],
      ]},
  ];
  let cur = guides[0];
  m.innerHTML = renderChrome("Documentation", "Documentation", "Follow a sample from the source data to a scored response.", `<a class="btn" href="#chart-builder">Open Chart Builder</a>`) + `
  <div class="grid g-docs">
    <div class="card tight"><h2>Guides</h2><div id="glist"></div></div>
    <div class="card" id="gbody"></div>
  </div>`;

  function show(g) {
    cur = g;
    $("#glist").innerHTML = guides.map(x => `<button class="guide-item ${x.id === cur.id ? "on" : ""}" data-gid="${x.id}">${esc(x.title)}</button>`).join("");
    document.querySelectorAll("[data-gid]").forEach(b => b.onclick = () => show(guides.find(x => x.id === b.dataset.gid)));
    $("#gbody").innerHTML = `
      <h2 style="font-size:32px;letter-spacing:-1px">${esc(cur.title)}</h2>
      <p class="muted" style="font-size:17px">${esc(cur.sub)}</p>
      <div class="divider"></div>
      ${cur.steps.map(([t, d], i) => `
        <div class="row" style="align-items:flex-start;margin:18px 0;flex-wrap:nowrap">
          <span class="pill live" style="width:32px;height:32px;justify-content:center;flex:none">${i + 1}</span>
          <div><h3 style="margin:0 0 4px">${esc(t)}</h3><p class="muted" style="margin:0">${esc(d)}</p></div>
        </div>`).join("")}
      <div style="margin-top:26px"><a class="btn sec" href="${cur.cta[1]}">${esc(cur.cta[0])}</a></div>`;
  }
  show(cur);
};

go();
