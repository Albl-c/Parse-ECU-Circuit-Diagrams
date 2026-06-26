// 前端 vanilla JS —— 拉 /api/runs 渲染 sidebar，点击 run 拉 /api/eval 渲染主体

// ============ Frontend v2 — Tab / 状态条 / Lightbox 框架 ============

const TAB_EVAL = "eval";
const TAB_PROMPT = "prompt";

function setActiveTab(name) {
  document.querySelectorAll(".tab-btn").forEach(b => {
    b.classList.toggle("active", b.dataset.tab === name);
  });
  document.querySelectorAll(".tab-pane").forEach(p => {
    p.classList.toggle("active", p.id === `tab-${name}`);
  });
}

function bindTabNav() {
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => setActiveTab(btn.dataset.tab));
  });
}

// ---- 状态条轮询 ----
let _statusPrevState = "idle";

async function pollStatus() {
  const bar = document.getElementById("status-bar");
  const labelEl = bar.querySelector(".status-label");
  const progEl = bar.querySelector(".status-progress");
  const curEl = bar.querySelector(".status-current");
  const elapsedEl = bar.querySelector(".status-elapsed");
  const cleanupBtn = document.getElementById("status-cleanup-btn");

  try {
    const res = await fetch("/api/status");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const s = await res.json();

    if (s.state === "idle") {
      bar.hidden = true;
      bar.classList.remove("error", "done");
      cleanupBtn.hidden = true;
      if (_statusPrevState === "done" || _statusPrevState === "running") {
        loadRuns();
      }
      _statusPrevState = "idle";
      return;
    }

    bar.hidden = false;
    bar.classList.toggle("error", s.state === "error");
    bar.classList.toggle("done", s.state === "done");
    cleanupBtn.hidden = s.state === "running";

    const iconMap = { running: "⏳", done: "✅", error: "❌" };
    bar.querySelector(".status-icon").textContent = iconMap[s.state] || "·";
    let label = `${s.version || "?"} ${s.state === "running" ? "测试中" : (s.state === "done" ? "完成" : "失败")}`;
    if (s.refine_error) label += " ⚠ refine 失败";
    labelEl.textContent = label;
    progEl.textContent = `${s.done ?? 0}/${s.total ?? 0} 完成`;
    curEl.textContent = s.current ? `当前 ${s.current}` : "";
    if (s.started_at) {
      const sec = Math.max(0, Math.floor(Date.now() / 1000 - s.started_at));
      elapsedEl.textContent = `${Math.floor(sec / 60)}m${sec % 60}s`;
    } else {
      elapsedEl.textContent = "";
    }

    if (_statusPrevState === "running" && s.state === "done") {
      loadRuns();
    }
    _statusPrevState = s.state;
  } catch (err) {
    bar.hidden = false;
    bar.classList.add("error");
    bar.querySelector(".status-label").textContent = `⚠ 状态未知: ${err.message}`;
  }
}

function bindCleanupBtn() {
  const btn = document.getElementById("status-cleanup-btn");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const r = await fetch("/api/cleanup", { method: "POST" });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        alert(`清理失败: ${d.error || r.status}`);
      }
    } finally {
      btn.disabled = false;
      pollStatus();
    }
  });
}

const CANONICAL_COLUMNS = ["ECU_Type", "Interface", "Device_Type", "Connector", "Index"];

document.addEventListener("DOMContentLoaded", () => {
  bindLightbox();
  try { bindTabNav(); } catch (e) { console.error("bindTabNav 失败:", e); }
  try { bindCleanupBtn(); } catch (e) { console.error("bindCleanupBtn 失败:", e); }
  try { bindCreateSubmit(); } catch (e) { console.error("bindCreateSubmit 失败:", e); }
  loadRuns();
  pollStatus();
  setInterval(pollStatus, 3000);
});

async function loadRuns() {
  const container = document.getElementById("runs-tree");
  try {
    const res = await fetch("/api/runs");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderSidebar(container, data);
  } catch (err) {
    container.innerHTML = `<p class="hint">加载失败: ${escapeHtml(err.message)}</p>`;
  }
}

function renderSidebar(container, versions) {
  if (!versions.length) {
    container.innerHTML = `<p class="hint">尚无 result/v*/，先跑 <code>loop round</code></p>`;
    return;
  }
  container.innerHTML = "";
  versions.forEach((v, idx) => {
    const block = document.createElement("div");
    block.className = "version-block";
    if (idx === 0) block.classList.add("open"); // 默认展开最新版本

    const header = document.createElement("div");
    header.className = "version-header";
    header.textContent = v.version;
    header.addEventListener("click", (ev) => {
      block.classList.toggle("open");
      setActiveTab(TAB_PROMPT);
      loadPromptView(v.version);
      ev.stopPropagation();
    });

    const ul = document.createElement("ul");
    ul.className = "run-list";
    v.runs.forEach(run => {
      const li = document.createElement("li");
      li.textContent = run;
      li.dataset.version = v.version;
      li.dataset.run = run;
      li.addEventListener("click", () => {
        document.querySelectorAll(".run-list li.active").forEach(el => el.classList.remove("active"));
        li.classList.add("active");
        setActiveTab(TAB_EVAL);
        loadEval(v.version, run);
      });
      ul.appendChild(li);
    });

    block.appendChild(header);
    block.appendChild(ul);
    container.appendChild(block);
  });
}

async function loadEval(version, run) {
  const title = document.getElementById("overview-title");
  const metricsEl = document.getElementById("overview-metrics");
  const metaEl = document.getElementById("overview-meta");
  const imagesEl = document.getElementById("images-list");

  title.textContent = `加载中 ${version} / ${run} …`;
  metricsEl.innerHTML = "";
  metaEl.textContent = "";
  imagesEl.innerHTML = "";

  try {
    const res = await fetch(`/api/eval/${encodeURIComponent(version)}/${encodeURIComponent(run)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderOverview(title, metricsEl, metaEl, data);
    renderImages(imagesEl, data.images || []);
  } catch (err) {
    title.textContent = `加载失败: ${err.message}`;
  }
}

function renderOverview(titleEl, metricsEl, metaEl, data) {
  titleEl.textContent = `${data.prompt_version || "?"} / ${data.run_id || "?"}`;
  const o = data.overall || {};
  metricsEl.innerHTML = "";
  metricsEl.appendChild(metricBox("F1", fmt(o.f1)));
  metricsEl.appendChild(metricBox("Precision", fmt(o.precision)));
  metricsEl.appendChild(metricBox("Recall", fmt(o.recall)));
  metricsEl.appendChild(metricBox("TP / FP / FN", `${o.tp ?? 0} / ${o.fp ?? 0} / ${o.fn ?? 0}`, true));

  const bits = [];
  if (data.n_images !== undefined) bits.push(`n_images=${data.n_images}`);
  if (data.prompt_sha) bits.push(`prompt_sha=${data.prompt_sha}`);
  metaEl.textContent = bits.join(" · ");
}

function metricBox(label, value, isCounts = false) {
  const box = document.createElement("div");
  box.className = "metric" + (isCounts ? " counts" : "");
  const l = document.createElement("span");
  l.className = "label";
  l.textContent = label;
  const v = document.createElement("span");
  v.className = "value";
  v.textContent = value;
  box.appendChild(l);
  box.appendChild(v);
  return box;
}

function fmt(x) {
  if (x === undefined || x === null) return "—";
  if (typeof x !== "number") return String(x);
  return x.toFixed(3);
}

function renderImages(container, images) {
  container.innerHTML = "";
  images.forEach(img => container.appendChild(buildImageCard(img)));
}

function buildImageCard(img) {
  const card = document.createElement("div");
  card.className = "image-card";

  // header
  const header = document.createElement("div");
  header.className = "image-card-header";
  const title = document.createElement("div");
  title.className = "image-card-title";
  title.textContent = img.image || "(未命名)";
  const score = document.createElement("div");
  score.className = "image-card-score";
  const s = img.scores || {};
  score.innerHTML = `F1 <span class="f1">${fmt(s.f1)}</span> · P ${fmt(s.precision)} · R ${fmt(s.recall)} · ${s.tp ?? 0}/${s.fp ?? 0}/${s.fn ?? 0}`;
  header.appendChild(title);
  header.appendChild(score);
  header.addEventListener("click", () => card.classList.toggle("open"));

  // body 上下布局
  const body = document.createElement("div");
  body.className = "image-card-body";

  // 1. 图片(可点放大)
  const imgPane = document.createElement("div");
  imgPane.className = "image-pane";
  if (img.image) {
    const im = document.createElement("img");
    im.src = `/img/${encodeURIComponent(img.image)}`;
    im.loading = "lazy";
    im.alt = img.image;
    im.addEventListener("click", () => openLightbox(im.src));
    im.onerror = () => {
      imgPane.innerHTML = `<div class="img-missing">图片缺失<br>${escapeHtml(img.image)}</div>`;
    };
    imgPane.appendChild(im);
  } else {
    imgPane.innerHTML = `<div class="img-missing">无 image 字段</div>`;
  }
  body.appendChild(imgPane);

  // 2. 图例
  const legend = document.createElement("div");
  legend.className = "legend";
  legend.innerHTML = `🟩 正确(TP) · 🟥 多预测(FP) · ⬜ 遗漏(FN)`;
  body.appendChild(legend);

  // 3. 两表并排
  const tablesRow = document.createElement("div");
  tablesRow.className = "tables-row";

  const statusByRowKey = buildStatusIndex(img);

  const predPane = document.createElement("div");
  predPane.className = "table-pane";
  predPane.appendChild(headerH4("Predicted"));
  predPane.appendChild(buildDiffTable(img.predicted_rows || [], statusByRowKey.predicted));

  const gtPane = document.createElement("div");
  gtPane.className = "table-pane";
  gtPane.appendChild(headerH4("Ground Truth"));
  gtPane.appendChild(buildDiffTable(img.gt_rows || [], statusByRowKey.gt));

  tablesRow.appendChild(predPane);
  tablesRow.appendChild(gtPane);
  body.appendChild(tablesRow);

  // 4. notes 折叠
  if (img.notes) {
    const det = document.createElement("details");
    det.className = "notes-toggle";
    const sum = document.createElement("summary");
    sum.textContent = "notes";
    const pre = document.createElement("pre");
    pre.textContent = img.notes;
    det.appendChild(sum);
    det.appendChild(pre);
    body.appendChild(det);
  }

  card.appendChild(header);
  card.appendChild(body);
  return card;
}

function headerH4(text) {
  const h = document.createElement("h4");
  h.textContent = text;
  return h;
}

// 用 eval.json diff.{tp,fp,fn} 反查每条 predicted/gt 行的状态。
// 不在 diff 里的行 → 无标色（理论上 scorer 会把所有行分到三类里之一）。
function buildStatusIndex(img) {
  const diff = img.diff || {};
  const predicted = new Map();
  const gt = new Map();

  (diff.tp || []).forEach(item => {
    const k = rowKey(item.row);
    predicted.set(k, "tp");
    if (item.matched_gt_idx !== undefined && img.gt_rows && img.gt_rows[item.matched_gt_idx]) {
      gt.set(rowKey(img.gt_rows[item.matched_gt_idx]) + `#${item.matched_gt_idx}`, "tp");
    }
  });
  (diff.fp || []).forEach(item => predicted.set(rowKey(item.row), "fp"));
  (diff.fn || []).forEach(item => gt.set(rowKey(item.row), "fn"));

  return { predicted, gt };
}

function rowKey(row) {
  if (!row) return "";
  return CANONICAL_COLUMNS.map(c => (row[c] ?? "")).join("");
}

function buildDiffTable(rows, statusMap) {
  const table = document.createElement("table");
  table.className = "diff";
  const thead = document.createElement("thead");
  const trh = document.createElement("tr");
  CANONICAL_COLUMNS.forEach(c => {
    const th = document.createElement("th");
    th.textContent = c;
    trh.appendChild(th);
  });
  thead.appendChild(trh);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  rows.forEach((row, i) => {
    const tr = document.createElement("tr");
    const k = rowKey(row);
    // GT 行可能在 statusMap 里以 key#idx 形式存在（TP 匹配的 GT 行），fallback 到普通 key
    let status = statusMap.get(k + `#${i}`) || statusMap.get(k);
    if (status) tr.className = status;
    CANONICAL_COLUMNS.forEach(c => {
      const td = document.createElement("td");
      td.textContent = row[c] ?? "";
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  return table;
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ============ Frontend v2 — Prompt tab ============

let _currentPromptVersion = null;

async function loadPromptView(version) {
  _currentPromptVersion = version;
  const titleEl = document.getElementById("prompt-title");
  const metaEl = document.getElementById("prompt-meta");
  const promptBlock = document.getElementById("prompt-block");
  const draftBlock = document.getElementById("draft-block");
  const createBlock = document.getElementById("create-block");

  titleEl.textContent = `加载 ${version} …`;
  metaEl.textContent = "";
  promptBlock.hidden = true;
  draftBlock.hidden = true;
  createBlock.hidden = true;

  let promptData = null;
  try {
    const r = await fetch(`/api/prompt/${encodeURIComponent(version)}`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    promptData = await r.json();
  } catch (err) {
    titleEl.textContent = `加载 ${version} 失败: ${err.message}`;
    return;
  }

  titleEl.textContent = `${version}${promptData.meta?.base ? ` (base: ${promptData.meta.base})` : ""}`;
  metaEl.textContent = promptData.meta?.date ? `date: ${promptData.meta.date}` : "";

  const changesUl = document.getElementById("prompt-changes");
  changesUl.innerHTML = "";
  (promptData.meta?.changes || []).forEach(c => {
    const li = document.createElement("li");
    li.textContent = typeof c === "string" ? c : JSON.stringify(c);
    changesUl.appendChild(li);
  });
  if (!(promptData.meta?.changes || []).length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "(无 changes 字段)";
    changesUl.appendChild(li);
  }

  document.getElementById("prompt-fulltext").textContent = promptData.prompt_md || "";
  promptBlock.hidden = false;

  let draftData = null;
  try {
    const r = await fetch(`/api/draft/${encodeURIComponent(version)}`);
    if (r.ok) draftData = await r.json();
  } catch (_) { /* 静默 */ }

  const draftTitle = document.getElementById("draft-title");
  const draftTa = document.getElementById("draft-textarea");
  if (draftData) {
    draftTitle.textContent = `最新 Refiner 草稿 (run ${draftData.run_id})`;
    draftTa.value = draftData.draft_md || "";
    draftBlock.hidden = false;
  } else {
    draftTitle.textContent = "无 Refiner 草稿(当前版本未跑过 round / refine 失败)";
    draftTa.value = "";
    draftBlock.hidden = false;
  }

  document.getElementById("create-version").value = "";
  document.getElementById("create-range").value = "";
  const changesTa = document.getElementById("create-changes");
  const changes = draftData?.changes || [];
  changesTa.value = changes.map(c => `- ${c}`).join("\n");
  document.getElementById("create-msg").textContent = "";
  document.getElementById("create-msg").className = "create-msg";
  createBlock.hidden = false;
}

function bindCreateSubmit() {
  const btn = document.getElementById("create-submit");
  btn.addEventListener("click", async () => {
    const version = document.getElementById("create-version").value.trim();
    const range = document.getElementById("create-range").value.trim();
    const promptText = document.getElementById("draft-textarea").value;
    const changesRaw = document.getElementById("create-changes").value;
    const msg = document.getElementById("create-msg");

    const changes = changesRaw.split("\n").map(s => {
      let t = s.trim();
      if (t.startsWith("- ")) t = t.slice(2).trim();
      else if (t.startsWith("-")) t = t.slice(1).trim();
      return t;
    }).filter(Boolean);

    if (!/^v[0-9]+$/.test(version)) {
      msg.textContent = "版本号格式错(应为 v<数字>)";
      msg.className = "create-msg error";
      return;
    }
    if (!promptText.trim()) {
      msg.textContent = "Prompt 内容为空,请先在草稿区填内容";
      msg.className = "create-msg error";
      return;
    }

    btn.disabled = true;
    msg.textContent = "提交中…";
    msg.className = "create-msg";
    try {
      const r = await fetch("/api/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          version,
          prompt_text: promptText,
          changes,
          image_range: range,
          base_version: _currentPromptVersion || "",
        }),
      });
      const data = await r.json().catch(() => ({}));
      if (r.status === 201) {
        msg.textContent = `已启动 ${version},切到 Eval tab 看进度`;
        msg.className = "create-msg ok";
        setActiveTab(TAB_EVAL);
        pollStatus();
      } else if (r.status === 409) {
        msg.textContent = `已有 run 在跑(${data.running || "?"}),等完成后再试`;
        msg.className = "create-msg error";
      } else {
        msg.textContent = `失败: ${data.error || r.status}`;
        msg.className = "create-msg error";
      }
    } catch (err) {
      msg.textContent = `网络错: ${err.message}`;
      msg.className = "create-msg error";
    } finally {
      btn.disabled = false;
    }
  });
}

// ============ Frontend v2 — Lightbox ============

let _lbScale = 1;
let _lbTx = 0;
let _lbTy = 0;
let _lbDragging = false;
let _lbDragStart = null;

function _lbApply() {
  const img = document.getElementById("lightbox-img");
  img.style.transform = `translate(${_lbTx}px, ${_lbTy}px) scale(${_lbScale})`;
}

function openLightbox(src) {
  const box = document.getElementById("lightbox");
  const img = document.getElementById("lightbox-img");
  img.src = src;
  _lbScale = 1; _lbTx = 0; _lbTy = 0;
  _lbApply();
  box.hidden = false;
}

function closeLightbox() {
  document.getElementById("lightbox").hidden = true;
}

function bindLightbox() {
  const box = document.getElementById("lightbox");
  const img = document.getElementById("lightbox-img");
  document.querySelector(".lightbox-close").addEventListener("click", (e) => {
    e.stopPropagation(); closeLightbox();
  });
  box.addEventListener("click", (e) => {
    if (e.target === box) closeLightbox();
  });
  box.addEventListener("wheel", (e) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 1.15 : 1 / 1.15;
    _lbScale = Math.min(5, Math.max(0.5, _lbScale * delta));
    _lbApply();
  }, { passive: false });
  img.addEventListener("mousedown", (e) => {
    _lbDragging = true;
    _lbDragStart = { x: e.clientX - _lbTx, y: e.clientY - _lbTy };
    e.preventDefault();
  });
  window.addEventListener("mousemove", (e) => {
    if (!_lbDragging) return;
    _lbTx = e.clientX - _lbDragStart.x;
    _lbTy = e.clientY - _lbDragStart.y;
    _lbApply();
  });
  window.addEventListener("mouseup", () => { _lbDragging = false; });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !box.hidden) closeLightbox();
  });
}
