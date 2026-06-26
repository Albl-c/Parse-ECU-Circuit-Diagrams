# Box Annotator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a single-file HTML tool at `tools/box_annotator.html` that overlays/extracts bounding boxes on a fixed PNG image, converting between PDF point coordinates (fitz-style, top-left origin, y-down) and image pixel coordinates.

**Architecture:** One self-contained HTML file with embedded CSS and JS. Pure functions for coordinate conversion are exposed on `window.__BA` and self-tested at page load (console assertions). Rendering uses a `<canvas>` element overlaid on (and sized to) an `<img>` element via a parent `position: relative` wrapper. State is held in a single `boxes` JavaScript array; the JSON textarea is just a serialized view of that array.

**Tech Stack:** Plain HTML5 / CSS / JavaScript (ES2020+). No bundler, no framework, no dependencies. Canvas 2D API for drawing. Clipboard API with `execCommand('copy')` fallback.

**Repository note:** This repo is NOT a git repo, so the plan does not include `git commit` steps. After each task, the engineer should manually verify by opening the HTML in a browser before proceeding.

**Spec:** `docs/superpowers/specs/2026-06-01-box-annotator-design.md`

---

## File Structure

| File                           | Responsibility                                                                              |
| ------------------------------ | ------------------------------------------------------------------------------------------- |
| `tools/box_annotator.html`     | Entire UI: layout, styling, image+canvas overlay, JSON editor, controls, conversion logic. |

Only one file is created. All code lives inside it. Conversion functions are exposed on `window.__BA` so they can be inspected from devtools and self-tested at startup.

---

## Constants (used throughout)

```
IMAGE_REL_PATH = "../test/pdf_processor/archived/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png"
PDF_REL_PATH   = "../pdfs/MD90 P-fit/archived - Copy/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf"
DEFAULT_DPI    = 300
DEFAULT_COLOR  = "#ff0000"
DEFAULT_LABEL  = ""        // empty = no label text on box
LINE_WIDTH     = 2         // px, screen-space (does not scale with zoom)
LABEL_FONT     = "12px sans-serif"
```

Both relative paths assume the HTML lives at `tools/box_annotator.html` and the user opens the page with `python -m http.server` from the repo root (or via `file://`).

---

### Task 1: Create HTML skeleton with image and path display

**Files:**
- Create: `tools/box_annotator.html`

- [ ] **Step 1: Create the file with full skeleton**

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <title>Box Annotator</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, "Segoe UI", sans-serif; font-size: 13px; display: flex; height: 100vh; }
    #left  { flex: 1; display: flex; flex-direction: column; min-width: 0; border-right: 1px solid #ccc; }
    #right { width: 380px; display: flex; flex-direction: column; padding: 8px; gap: 8px; }
    #paths { padding: 6px 10px; background: #f5f5f5; border-bottom: 1px solid #ddd; font-family: monospace; font-size: 12px; }
    #paths div { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    #canvas-wrap { flex: 1; position: relative; overflow: hidden; background: #333; }
    #img-base, #canvas { position: absolute; top: 0; left: 0; transform-origin: 0 0; }
    #canvas { pointer-events: auto; }
    #status { padding: 4px 10px; background: #eee; border-top: 1px solid #ddd; font-family: monospace; font-size: 12px; min-height: 22px; }
    label { display: block; font-size: 12px; color: #555; margin-bottom: 2px; }
    input[type=number], input[type=text], input[type=color] { width: 100%; padding: 3px 6px; font-size: 13px; }
    #json { flex: 1; width: 100%; font-family: monospace; font-size: 12px; padding: 6px; min-height: 200px; }
    .row { display: flex; gap: 6px; }
    .row > div { flex: 1; }
    button { padding: 6px 10px; font-size: 13px; cursor: pointer; }
    #err { color: #c00; font-size: 12px; min-height: 16px; }
    #list { font-family: monospace; font-size: 11px; max-height: 140px; overflow-y: auto; border: 1px solid #ddd; padding: 4px; }
  </style>
</head>
<body>
  <div id="left">
    <div id="paths">
      <div>图片: <span id="img-path"></span></div>
      <div>PDF : <span id="pdf-path"></span></div>
    </div>
    <div id="canvas-wrap">
      <img id="img-base" alt="">
      <canvas id="canvas"></canvas>
    </div>
    <div id="status">&nbsp;</div>
  </div>
  <div id="right">
    <div class="row">
      <div><label>DPI</label><input id="dpi" type="number" value="300" min="72" max="1200"></div>
      <div><label>默认颜色</label><input id="color" type="color" value="#ff0000"></div>
    </div>
    <div><label>默认 label</label><input id="label" type="text" value=""></div>
    <div><label>Boxes JSON</label></div>
    <textarea id="json" spellcheck="false">[]</textarea>
    <div id="err"></div>
    <div class="row">
      <button id="btn-apply">应用 JSON</button>
      <button id="btn-copy">复制 JSON</button>
      <button id="btn-clear">清空</button>
    </div>
    <div><label>框列表</label></div>
    <div id="list"></div>
  </div>

<script>
const IMAGE_REL_PATH = "../test/pdf_processor/archived/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png";
const PDF_REL_PATH   = "../pdfs/MD90 P-fit/archived - Copy/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf";

document.getElementById('img-path').textContent = IMAGE_REL_PATH;
document.getElementById('pdf-path').textContent = PDF_REL_PATH;

const imgEl = document.getElementById('img-base');
imgEl.src = IMAGE_REL_PATH;
imgEl.onerror = () => {
  document.getElementById('status').innerHTML =
    `<span style="color:#c00">无法加载图片: ${IMAGE_REL_PATH}，请确认文件存在或用 HTTP server 打开页面</span>`;
};
</script>
</body>
</html>
```

- [ ] **Step 2: Verify in browser**

From the repo root run:
```bash
cd /home/chenxinyu/cl && python -m http.server 8000
```
Open `http://localhost:8000/tools/box_annotator.html`.

Expected:
- Two-pane layout, right pane ~380px wide.
- 顶部显示两个路径（图片 + PDF）。
- 图片显示在左侧画布区（很大，可能超出可视区域 — 暂时不滚动是正常的）。
- 右侧有 DPI/颜色/label 输入、JSON 文本框、三个按钮、框列表区域。
- 状态栏空白。
- If image path is wrong: status bar shows red "无法加载图片..." message.

---

### Task 2: Add coordinate conversion functions with startup self-test

**Files:**
- Modify: `tools/box_annotator.html` (add to the existing `<script>` block, after the `imgEl.onerror` line)

- [ ] **Step 1: Append conversion functions + self-test inside the existing `<script>`**

Add this code at the bottom of the existing `<script>` block (before `</script>`):

```javascript
// ---- coordinate conversion ----------------------------------------------
// fitz default: top-left origin, y-down. Same orientation as canvas pixels.
// scale = DPI / 72

function pdfToImg(pdfCoord, dpi) {
  const s = dpi / 72;
  return {
    x: pdfCoord.x * s,
    y: pdfCoord.y * s,
    w: pdfCoord.w * s,
    h: pdfCoord.h * s,
  };
}

function imgToPdf(imgCoord, dpi) {
  const s = dpi / 72;
  const round2 = (v) => Math.round(v * 100) / 100;
  return {
    x: round2(imgCoord.x / s),
    y: round2(imgCoord.y / s),
    w: round2(imgCoord.w / s),
    h: round2(imgCoord.h / s),
  };
}

window.__BA = { pdfToImg, imgToPdf };

// ---- startup self-test (logs PASS/FAIL to console) ----------------------
(function selfTest() {
  const eq = (a, b, eps = 1e-6) => Math.abs(a - b) < eps;
  const cases = [];

  // Case A: 300 DPI, simple integer point
  const a = pdfToImg({ x: 100, y: 200, w: 50, h: 50 }, 300);
  cases.push(['pdfToImg @300 x', eq(a.x, 100 * 300 / 72)]);
  cases.push(['pdfToImg @300 y', eq(a.y, 200 * 300 / 72)]);
  cases.push(['pdfToImg @300 w', eq(a.w, 50  * 300 / 72)]);

  // Case B: roundtrip should be identity (within rounding)
  const r = imgToPdf(pdfToImg({ x: 120.5, y: 340.25, w: 40, h: 40 }, 300), 300);
  cases.push(['roundtrip x', eq(r.x, 120.5, 0.01)]);
  cases.push(['roundtrip y', eq(r.y, 340.25, 0.01)]);
  cases.push(['roundtrip w', eq(r.w, 40, 0.01)]);

  // Case C: imgToPdf rounds to 2 decimals
  const c = imgToPdf({ x: 416.6666, y: 0, w: 0, h: 0 }, 300);
  cases.push(['imgToPdf rounds to 2dp', c.x === 100 || c.x === 99.99 || c.x === 100.0]);

  // Case D: different DPI
  const d = pdfToImg({ x: 72, y: 0, w: 0, h: 0 }, 150);
  cases.push(['pdfToImg @150', eq(d.x, 150)]);

  const failed = cases.filter(([_, ok]) => !ok);
  if (failed.length === 0) {
    console.log(`%c[BA] self-test PASS (${cases.length}/${cases.length})`, 'color:green');
  } else {
    console.error('[BA] self-test FAIL:', failed.map(([n]) => n).join(', '));
  }
})();
```

- [ ] **Step 2: Reload page and check devtools console**

Reload `http://localhost:8000/tools/box_annotator.html`, open browser devtools console.

Expected: green log line `[BA] self-test PASS (7/7)`. No red errors.

Bonus check — type into the console:
```javascript
__BA.pdfToImg({x:100,y:100,w:50,h:50}, 300)
```
Expected: `{x: 416.666..., y: 416.666..., w: 208.333..., h: 208.333...}`

---

### Task 3: Render boxes from JSON onto canvas

**Files:**
- Modify: `tools/box_annotator.html` (append to `<script>`)

- [ ] **Step 1: Add state, canvas sizing, and `render()` function**

Append at the bottom of the `<script>` block:

```javascript
// ---- constants ----------------------------------------------------------
const LINE_WIDTH = 2;

// ---- state --------------------------------------------------------------
let boxes = [];          // array of {x,y,w,h,label?,color?} in PDF coords
let selectedIdx = -1;    // index into boxes; -1 = none
let zoomFactor = 1;      // display scale (CSS pixels per image pixel)
let panX = 0, panY = 0;  // CSS-px offset of image inside #canvas-wrap

const canvas = document.getElementById('canvas');
const ctx = canvas.getContext('2d');
const wrap = document.getElementById('canvas-wrap');
const errEl = document.getElementById('err');
const listEl = document.getElementById('list');

function getDpi() {
  const v = parseFloat(document.getElementById('dpi').value);
  return (isFinite(v) && v > 0) ? v : 300;
}
function getDefaultColor() { return document.getElementById('color').value || '#ff0000'; }
function getDefaultLabel() { return document.getElementById('label').value || ''; }

// Sync canvas pixel size to the image's natural pixel size, and apply zoom/pan via CSS transform.
function syncTransform() {
  const t = `translate(${panX}px, ${panY}px) scale(${zoomFactor})`;
  imgEl.style.transform = t;
  canvas.style.transform = t;
}

function onImageReady() {
  canvas.width  = imgEl.naturalWidth;
  canvas.height = imgEl.naturalHeight;
  // Fit-to-width on initial load
  const wrapW = wrap.clientWidth;
  zoomFactor = Math.min(1, wrapW / imgEl.naturalWidth);
  panX = 0; panY = 0;
  syncTransform();
  render();
}
imgEl.addEventListener('load', onImageReady);
// In case the image was cached and finished loading before the listener was attached:
if (imgEl.complete && imgEl.naturalWidth > 0) onImageReady();

// Render all boxes (in image-pixel space, since canvas == image pixels).
function render() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const dpi = getDpi();
  // Line width / font drawn in image-pixel space, so we divide by zoom to keep them visually constant.
  const lw = LINE_WIDTH / zoomFactor;
  const fontPx = 12 / zoomFactor;
  ctx.font = `${fontPx}px sans-serif`;
  ctx.textBaseline = 'bottom';

  boxes.forEach((b, i) => {
    const p = pdfToImg(b, dpi);
    const color = b.color || getDefaultColor();
    ctx.strokeStyle = color;
    ctx.lineWidth = (i === selectedIdx) ? lw * 1.5 : lw;
    if (i === selectedIdx) {
      ctx.shadowColor = 'rgba(255,255,255,0.8)';
      ctx.shadowBlur = 4 / zoomFactor;
    } else {
      ctx.shadowBlur = 0;
    }
    ctx.strokeRect(p.x, p.y, p.w, p.h);
    ctx.shadowBlur = 0;

    if (b.label) {
      const text = b.label;
      const padX = 4 / zoomFactor, padY = 2 / zoomFactor;
      const m = ctx.measureText(text);
      const tw = m.width + padX * 2;
      const th = fontPx + padY * 2;
      // Label rectangle at top-right outside the box
      const lx = p.x + p.w - tw;
      const ly = p.y - th;
      ctx.fillStyle = color;
      ctx.fillRect(lx, ly, tw, th);
      ctx.fillStyle = '#fff';
      ctx.fillText(text, lx + padX, ly + th - padY);
    }
  });

  renderList();
}

function renderList() {
  if (boxes.length === 0) { listEl.textContent = '(无)'; return; }
  listEl.innerHTML = boxes.map((b, i) => {
    const sel = (i === selectedIdx) ? 'background:#ffe;' : '';
    const lbl = b.label || '-';
    return `<div style="${sel}">#${i+1} ${lbl}  pdf(${b.x},${b.y},${b.w},${b.h})</div>`;
  }).join('');
}
```

Note: The `LINE_WIDTH` constant is also declared at the top of the spec; here we declare it once inside the script for self-containment. If you already added a `const LINE_WIDTH` earlier, remove the duplicate.

- [ ] **Step 2: Wire up the "应用 JSON" button**

Append at the bottom of the `<script>` block:

```javascript
function applyJson() {
  errEl.textContent = '';
  let parsed;
  try {
    parsed = JSON.parse(document.getElementById('json').value);
  } catch (e) {
    errEl.textContent = 'JSON 语法错误: ' + e.message;
    return;
  }
  if (!Array.isArray(parsed)) {
    errEl.textContent = 'JSON 顶层必须是数组';
    return;
  }
  for (let i = 0; i < parsed.length; i++) {
    const b = parsed[i];
    for (const k of ['x','y','w','h']) {
      if (typeof b[k] !== 'number' || !isFinite(b[k])) {
        errEl.textContent = `第 ${i+1} 项缺少数值字段 "${k}"`;
        return;
      }
    }
  }
  boxes = parsed;
  selectedIdx = -1;
  render();
}
document.getElementById('btn-apply').addEventListener('click', applyJson);

// Re-render when DPI changes (boxes are in PDF coords, so display must reflow)
document.getElementById('dpi').addEventListener('change', render);
```

- [ ] **Step 3: Manual verification**

Reload the page. In the JSON textarea paste:
```json
[{"x":100,"y":100,"w":50,"h":50,"label":"t1"},{"x":200,"y":200,"w":80,"h":40,"label":"t2","color":"#00aa00"}]
```
Click **应用 JSON**.

Expected:
- A red square near the top-left of the image (around image pixel 417,417, since 100 * 300/72 ≈ 416.67), with "t1" label at its top-right.
- A green rectangle further down/right with "t2" label.
- 框列表 shows two rows.
- No red error in `#err`.

Test error path: paste `[{"x":1}]`, click apply. Expected: red error "第 1 项缺少数值字段 \"y\"" and boxes unchanged on canvas.

---

### Task 4: Wheel zoom + middle-click/space pan

**Files:**
- Modify: `tools/box_annotator.html` (append to `<script>`)

- [ ] **Step 1: Add wheel zoom**

Append:

```javascript
// ---- wheel zoom (around mouse cursor) -----------------------------------
wrap.addEventListener('wheel', (e) => {
  e.preventDefault();
  const rect = wrap.getBoundingClientRect();
  const mx = e.clientX - rect.left;
  const my = e.clientY - rect.top;
  // Image-pixel under cursor BEFORE zoom
  const imgX = (mx - panX) / zoomFactor;
  const imgY = (my - panY) / zoomFactor;

  const factor = (e.deltaY < 0) ? 1.15 : 1 / 1.15;
  zoomFactor = Math.max(0.05, Math.min(20, zoomFactor * factor));

  // Keep the same image-pixel under the cursor AFTER zoom
  panX = mx - imgX * zoomFactor;
  panY = my - imgY * zoomFactor;
  syncTransform();
  render(); // re-render to update line widths
}, { passive: false });
```

- [ ] **Step 2: Add middle-click pan (and space+left-click)**

Append:

```javascript
// ---- pan ----------------------------------------------------------------
let panState = null;     // {sx, sy, startPanX, startPanY}
let spaceHeld = false;

window.addEventListener('keydown', (e) => { if (e.code === 'Space') spaceHeld = true; });
window.addEventListener('keyup',   (e) => { if (e.code === 'Space') spaceHeld = false; });

wrap.addEventListener('mousedown', (e) => {
  if (e.button === 1 || (e.button === 0 && spaceHeld)) {
    panState = { sx: e.clientX, sy: e.clientY, startPanX: panX, startPanY: panY };
    e.preventDefault();
  }
});
window.addEventListener('mousemove', (e) => {
  if (!panState) return;
  panX = panState.startPanX + (e.clientX - panState.sx);
  panY = panState.startPanY + (e.clientY - panState.sy);
  syncTransform();
});
window.addEventListener('mouseup', () => { panState = null; });
```

- [ ] **Step 3: Manual verification**

Reload. Verify:
- Scrolling the wheel over the image zooms in/out, centered on the cursor.
- Holding the middle mouse button (or Space + left-drag) pans the image.
- Boxes from Task 3 still appear correctly and don't get fatter / disappear when zooming far in.

---

### Task 5: Drag to create new boxes

**Files:**
- Modify: `tools/box_annotator.html` (append to `<script>`)

- [ ] **Step 1: Add drag-to-create logic**

Append:

```javascript
// ---- drag to draw new boxes ---------------------------------------------
let drawState = null;    // {startImgX, startImgY, curImgX, curImgY}

function eventToImgPx(e) {
  const rect = wrap.getBoundingClientRect();
  const mx = e.clientX - rect.left;
  const my = e.clientY - rect.top;
  return { x: (mx - panX) / zoomFactor, y: (my - panY) / zoomFactor };
}

wrap.addEventListener('mousedown', (e) => {
  if (panState) return;                // pan in progress
  if (e.button !== 0 || spaceHeld) return;
  const p = eventToImgPx(e);
  drawState = { startImgX: p.x, startImgY: p.y, curImgX: p.x, curImgY: p.y };
  selectedIdx = -1;
});

window.addEventListener('mousemove', (e) => {
  if (!drawState) return;
  const p = eventToImgPx(e);
  drawState.curImgX = p.x;
  drawState.curImgY = p.y;
  render();
  // Draw the in-progress rectangle
  const x = Math.min(drawState.startImgX, drawState.curImgX);
  const y = Math.min(drawState.startImgY, drawState.curImgY);
  const w = Math.abs(drawState.curImgX - drawState.startImgX);
  const h = Math.abs(drawState.curImgY - drawState.startImgY);
  ctx.strokeStyle = getDefaultColor();
  ctx.lineWidth = LINE_WIDTH / zoomFactor;
  ctx.setLineDash([6 / zoomFactor, 4 / zoomFactor]);
  ctx.strokeRect(x, y, w, h);
  ctx.setLineDash([]);
});

window.addEventListener('mouseup', (e) => {
  if (!drawState) return;
  const ds = drawState;
  drawState = null;
  const x = Math.min(ds.startImgX, ds.curImgX);
  const y = Math.min(ds.startImgY, ds.curImgY);
  const w = Math.abs(ds.curImgX - ds.startImgX);
  const h = Math.abs(ds.curImgY - ds.startImgY);
  if (w < 2 || h < 2) { render(); return; }   // ignore tiny clicks
  const pdf = imgToPdf({ x, y, w, h }, getDpi());
  const newBox = { x: pdf.x, y: pdf.y, w: pdf.w, h: pdf.h };
  const lbl = getDefaultLabel();
  if (lbl) newBox.label = lbl;
  newBox.color = getDefaultColor();
  boxes.push(newBox);
  selectedIdx = boxes.length - 1;
  syncJsonFromBoxes();
  render();
});

function syncJsonFromBoxes() {
  document.getElementById('json').value = JSON.stringify(boxes, null, 2);
}
```

- [ ] **Step 2: Manual verification**

Reload. Clear the JSON textarea, click 应用 JSON (boxes should be empty, list says "(无)").

- Left-drag a rectangle on the image. On release:
  - A red box appears.
  - JSON textarea updates with one object — x/y/w/h are PDF point values with at most 2 decimals.
  - 框列表 shows `#1 - pdf(...)`.
- Change 默认 label to `pin1`, draw another box. New JSON object includes `"label":"pin1"` and `"color":"#ff0000"`, and the box has "pin1" rendered at its top-right.
- Change 默认颜色 to green, draw another. New box is green; its JSON entry includes `"color":"#00ff00"` (approx).

---

### Task 6: Click to select + Delete to remove

**Files:**
- Modify: `tools/box_annotator.html` (append to `<script>`)

- [ ] **Step 1: Add hit-testing on mousedown when not panning/drawing**

Locate the existing mousedown handler for drawing (added in Task 5). Replace it with the version below, which first hit-tests existing boxes; if the click lands inside one, it selects that box instead of starting a new draw.

```javascript
// Replace the mousedown handler from Task 5 with this:
wrap.addEventListener('mousedown', (e) => {
  if (panState) return;
  if (e.button !== 0 || spaceHeld) return;
  const p = eventToImgPx(e);
  const dpi = getDpi();

  // Hit-test boxes (topmost = last drawn = highest index wins)
  let hit = -1;
  for (let i = boxes.length - 1; i >= 0; i--) {
    const ip = pdfToImg(boxes[i], dpi);
    if (p.x >= ip.x && p.x <= ip.x + ip.w && p.y >= ip.y && p.y <= ip.y + ip.h) {
      hit = i; break;
    }
  }
  if (hit >= 0) {
    selectedIdx = hit;
    render();
    return; // do not start a new draw
  }

  selectedIdx = -1;
  drawState = { startImgX: p.x, startImgY: p.y, curImgX: p.x, curImgY: p.y };
});
```

**Important:** also delete the old (now-duplicate) `wrap.addEventListener('mousedown', ...)` block that was added in Task 5 — there must be only one mousedown handler on `wrap` for drawing/selection.

- [ ] **Step 2: Add Delete key handler**

Append:

```javascript
window.addEventListener('keydown', (e) => {
  if (e.code === 'Delete' || e.code === 'Backspace') {
    // Don't steal Backspace from text fields
    const tag = (e.target.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea') return;
    if (selectedIdx >= 0 && selectedIdx < boxes.length) {
      boxes.splice(selectedIdx, 1);
      selectedIdx = -1;
      syncJsonFromBoxes();
      render();
      e.preventDefault();
    }
  }
});
```

- [ ] **Step 3: Manual verification**

Reload. Draw 3 boxes. Then:
- Click on the middle box. It should render thicker with a subtle white glow, and 框列表 highlights it.
- Press Delete. That box disappears from canvas, JSON, and list. The remaining 2 boxes renumber.
- Click an empty area: selection clears (box returns to normal thickness on next hover/draw — verify selected row in list is no longer highlighted).
- Backspace inside the JSON textarea should NOT delete a selected box (typing still works).

---

### Task 7: Hover status bar + Clear / Copy buttons

**Files:**
- Modify: `tools/box_annotator.html` (append to `<script>`)

- [ ] **Step 1: Add mousemove status update**

Append:

```javascript
// ---- hover status -------------------------------------------------------
const statusEl = document.getElementById('status');

wrap.addEventListener('mousemove', (e) => {
  if (drawState || panState) return; // those use their own feedback
  const p = eventToImgPx(e);
  const dpi = getDpi();
  // Find topmost box under cursor (if any)
  let hoverIdx = -1;
  for (let i = boxes.length - 1; i >= 0; i--) {
    const ip = pdfToImg(boxes[i], dpi);
    if (p.x >= ip.x && p.x <= ip.x + ip.w && p.y >= ip.y && p.y <= ip.y + ip.h) {
      hoverIdx = i; break;
    }
  }
  if (hoverIdx >= 0) {
    const b = boxes[hoverIdx];
    const ip = pdfToImg(b, dpi);
    statusEl.textContent =
      `#${hoverIdx+1} ${b.label||'-'}  ` +
      `pdf(${b.x}, ${b.y}, ${b.w}, ${b.h})  ` +
      `px(${ip.x.toFixed(0)}, ${ip.y.toFixed(0)}, ${ip.w.toFixed(0)}, ${ip.h.toFixed(0)})`;
  } else {
    const pdfP = imgToPdf({x:p.x, y:p.y, w:0, h:0}, dpi);
    statusEl.textContent = `cursor  pdf(${pdfP.x}, ${pdfP.y})  px(${p.x.toFixed(0)}, ${p.y.toFixed(0)})`;
  }
});

wrap.addEventListener('mouseleave', () => { statusEl.innerHTML = '&nbsp;'; });
```

- [ ] **Step 2: Wire up "清空" and "复制 JSON"**

Append:

```javascript
document.getElementById('btn-clear').addEventListener('click', () => {
  boxes = [];
  selectedIdx = -1;
  document.getElementById('json').value = '[]';
  errEl.textContent = '';
  render();
});

document.getElementById('btn-copy').addEventListener('click', async () => {
  const text = JSON.stringify(boxes, null, 2);
  document.getElementById('json').value = text;
  let ok = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch (_) { /* fall through to fallback */ }
  if (!ok) {
    // Fallback for file:// or older browsers
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    document.body.removeChild(ta);
  }
  statusEl.textContent = ok ? `已复制 ${boxes.length} 个框到剪贴板` : '复制失败，请手动从 JSON 框 Ctrl+A 复制';
  setTimeout(() => { if (statusEl.textContent.startsWith('已复制') || statusEl.textContent.startsWith('复制失败')) statusEl.innerHTML = '&nbsp;'; }, 2000);
});
```

- [ ] **Step 3: Manual verification**

Reload, paste a couple of boxes via JSON, then apply.

- Move the cursor over a box: status bar shows `#N label pdf(...) px(...)`.
- Move the cursor over empty image area: status bar shows `cursor pdf(x,y) px(x,y)`.
- Click **清空**: all boxes disappear, JSON textarea becomes `[]`, list says `(无)`.
- Draw some boxes, then click **复制 JSON**: paste somewhere (e.g., another tab) and confirm the JSON matches the textarea. Status bar briefly says "已复制 N 个框到剪贴板".

---

### Task 8: Final acceptance run-through

**Files:** none (manual checklist from the spec)

- [ ] **Step 1: Run the 7-item acceptance checklist from the spec**

From `docs/superpowers/specs/2026-06-01-box-annotator-design.md` § Testing. Run each item in a fresh page reload:

1. Open the page (via `python -m http.server` or `file://` direct double-click). Image loads.
2. Paste `[{"x":100,"y":100,"w":50,"h":50,"label":"t1"}]` → apply → red box + "t1" label appears near the top-left.
3. Draw a new box with the mouse → JSON region gets a new entry with sensible coordinates.
4. Zoom in (wheel), then draw another box → coordinates still correct (compare px ≈ pdf × DPI/72).
5. Click an existing box → it highlights → Delete → it disappears from canvas, JSON, and list.
6. Click "复制 JSON" → paste into a scratch buffer → confirm full JSON.
7. Change DPI to 150 → boxes shrink to half-size on screen (because the same PDF coords map to fewer image pixels). Draw a new box → its PDF coords reflect the new DPI.

- [ ] **Step 2: Document any deviations**

If any checklist item failed, file a follow-up note in the same plan file under a new `## Issues` section, listing: which step, what went wrong, root cause, and proposed fix. Do not silently fix and claim done.

- [ ] **Step 3: Report completion**

Report to the user: "Box annotator complete at `tools/box_annotator.html`. Spec checklist 7/7 PASS. Open via `python -m http.server` from repo root → `/tools/box_annotator.html`."
