# Prompt Refinement Loop — Completion Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the remaining gaps in the spec at `docs/superpowers/specs/2026-05-22-prompt-refinement-loop-design.md` so all §8 acceptance criteria pass.

**Architecture:** The loader / scorer / frontend / refiner components and the `loop` CLI are already implemented and 50 unit tests pass. What's left is (a) one missing config block in `prompts/v2/meta.yaml`, (b) end-to-end smoke runs of `round` / `serve` / `refine` against real data, and (c) committing the artifacts so subsequent runs have a baseline.

**Tech Stack:** Python 3, argparse, Flask, anthropic SDK, pytest, PyYAML, python-dotenv. Real Qwen + Anthropic API calls (network required for Tasks 2, 4, 5).

---

## Implementation Status Snapshot (read before starting)

Already on disk and tested (do NOT re-implement):

| Component | Path | Status |
|---|---|---|
| CLI dispatcher | `loop/__main__.py`, `loop/paths.py`, `loop/run.py` | done |
| GT loader | `ground_truth/loader.py`, `ground_truth/__main__.py` | done, 11 JSONs in `ground_truth/truth_table/` |
| Scorer | `scorer/score.py`, `scorer/match.py`, `scorer/__main__.py` | done |
| Frontend | `frontend/app.py`, `frontend/templates/index.html`, `frontend/static/{app.js,style.css}` | done (serves on `--port 5500` by default; user has been running on `5050`) |
| Refiner | `refiner/refine.py`, `refiner/__main__.py`, `refiner/instruction.md` | done, never executed end-to-end |
| Prompt loader | `prompts/loader.py` | done |
| v1 meta | `prompts/v1/meta.yaml` | has `output_schema` + `normalize` |
| Test suite | `tests/test_*.py` (50 tests) | all pass (`pytest tests/ -q` → `50 passed`) |
| Existing runs | `result/v1/20260522_061340/`, `result/v1/20260522_062853/` | partial (`--only 1`) v1 runs |

Genuine remaining work:

1. `prompts/v2/meta.yaml` lacks `output_schema` + `normalize` → blocks `loop score --prompt v2` (spec §5.1 + §6.1).
2. No full 11-image v1 round has been executed → §8.2 unverified.
3. Frontend has not been opened against a real eval.json end-to-end in this session → §8.3 unverified; user reports "一直转圈" on port 5050.
4. `loop refine --prompt v1` has never been run → `refiner/drafts/` does not exist; §8.4 unverified.
5. `loop round --prompt v2` has never been run → §8.5 unverified.

Tasks below address exactly these five gaps. Two parallel-execution branches: Tasks 1–4 are sequential (depend on each other); Task 5 depends on Task 1 and Task 2 only.

---

## File Structure

| File | Action | Why |
|---|---|---|
| `prompts/v2/meta.yaml` | Modify (append two blocks) | Add `output_schema` and `normalize` so scorer can map v2 raw → canonical |
| `result/v1/<new_run_id>/{raw,eval}.json` | Create (by `loop round`) | Full 11-image baseline run |
| `refiner/drafts/v2.prompt.md` | Create (by `loop refine`) | Verify refiner produces concrete suggestions |
| `result/v2/<new_run_id>/{raw,eval}.json` | Create (by `loop round`) | Verify v2 closes the loop with new meta.yaml |
| `tests/test_meta_schema.py` | Create | TDD guard: every `prompts/v*/meta.yaml` must declare `output_schema` + `normalize` |

No source code changes beyond Task 1 (yaml) and Task 3 (test file). All other tasks are command-line verification with explicit success criteria.

---

## Task 1: Add `output_schema` + `normalize` to `prompts/v2/meta.yaml`

**Files:**
- Create: `tests/test_meta_schema.py`
- Modify: `prompts/v2/meta.yaml` (append two top-level blocks after `changes:` list)

**Background:** The scorer reads `output_schema` to rename raw model keys (`device_type`, `connector`, ...) into canonical GT column names (`Device_Type`, `Connector`, ...), and reads `normalize` to control matching strictness. Without these blocks, `loop score --prompt v2` crashes or produces meaningless 0 scores. v2 uses the renamed `device_type` key (vs. v1's `connected_device`) and emits a tighter connector format that already matches GT, so `strip_parens` can be off.

- [ ] **Step 1: Write a failing test that scans every prompt version's meta.yaml**

Create `tests/test_meta_schema.py`:

```python
"""Guard: every prompts/v*/meta.yaml must declare output_schema + normalize.

scorer/score.py reads both at runtime; missing them silently corrupts F1.
"""
from pathlib import Path

import pytest
import yaml

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
REQUIRED_SCHEMA_KEYS = {"ecu_type", "interface", "connector", "index"}
REQUIRED_NORMALIZE_KEYS = {"trim", "collapse_ws", "strip_parens", "case_insensitive"}


def _version_dirs():
    return sorted(p for p in PROMPTS_DIR.iterdir() if p.is_dir() and p.name.startswith("v"))


@pytest.mark.parametrize("vdir", _version_dirs(), ids=lambda p: p.name)
def test_meta_has_output_schema_and_normalize(vdir):
    meta_path = vdir / "meta.yaml"
    assert meta_path.exists(), f"missing {meta_path}"
    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8"))

    schema = meta.get("output_schema")
    assert isinstance(schema, dict), f"{vdir.name}: output_schema missing or not a dict"
    missing_schema = REQUIRED_SCHEMA_KEYS - set(schema.keys())
    assert not missing_schema, f"{vdir.name}: output_schema missing keys {missing_schema}"
    # device-type slot must exist under one of the two known raw key names
    assert "device_type" in schema or "connected_device" in schema, (
        f"{vdir.name}: output_schema must map either 'device_type' or 'connected_device' to a canonical column"
    )

    norm = meta.get("normalize")
    assert isinstance(norm, dict), f"{vdir.name}: normalize missing or not a dict"
    missing_norm = REQUIRED_NORMALIZE_KEYS - set(norm.keys())
    assert not missing_norm, f"{vdir.name}: normalize missing keys {missing_norm}"
```

- [ ] **Step 2: Run it and confirm it fails for v2**

Run: `source venv/bin/activate && pytest tests/test_meta_schema.py -v`
Expected: v1 case PASSES, v2 case FAILS with `output_schema missing or not a dict`.

- [ ] **Step 3: Append schema + normalize to v2 meta.yaml**

Append exactly the following to the END of `prompts/v2/meta.yaml` (after the `changes:` list, no leading whitespace):

```yaml
output_schema:
  ecu_type: ECU_Type
  interface: Interface
  device_type: Device_Type
  connector: Connector
  index: Index
normalize:
  trim: true
  collapse_ws: true
  strip_parens: false
  case_insensitive: true
```

Rationale per spec §4.1: v2 renames `connected_device` → `device_type`, so the schema maps the new key. `strip_parens` is `false` because v2's `device_type` should already be free of parenthetical annotations (the prompt forbids them), so stripping would mask real disagreements.

- [ ] **Step 4: Rerun the test and confirm both versions pass**

Run: `pytest tests/test_meta_schema.py -v`
Expected: both v1 and v2 cases PASS.

- [ ] **Step 5: Run the full test suite to confirm no regression**

Run: `pytest tests/ -q`
Expected: `52 passed` (50 prior + 2 new parametrized cases).

- [ ] **Step 6: Commit**

```bash
git add tests/test_meta_schema.py prompts/v2/meta.yaml
git commit -m "feat(prompts): add output_schema + normalize to v2 meta.yaml + schema guard test"
```

---

## Task 2: End-to-end v1 round (full 11 images)

**Files:**
- Create: `result/v1/<new_run_id>/raw.json`, `result/v1/<new_run_id>/eval.json`, `result/v1/<new_run_id>/runner.log`

**Background:** Existing v1 runs (`20260522_061340`, `20260522_062853`) only have 1 image's worth of data (`--only 1`). Spec §8.2 requires a full 11-image round with `overall.f1` strictly between 0 and 1. This task is a real network call to the Qwen API (~50 minutes per spec §7 risk row) — schedule accordingly. Costs Qwen tokens.

- [ ] **Step 1: Pre-flight: confirm GT + archived images are in place**

Run:
```bash
ls ground_truth/truth_table/ | wc -l        # expect: 11
ls pdf_processor/archived/*.png | wc -l     # expect: 11 (or more if extra)
source venv/bin/activate && python -c "from config import settings; print('QWEN ok' if settings.QWEN_API_KEY and settings.QWEN_API_KEY != 'QWEN_API_KE' else 'MISSING'); print('ARCHIVED:', settings.ARCHIVED_IMAGES_DIR)"
```
Expected: `11`, `11`, `QWEN ok`, valid archived path.
If `MISSING`: stop — user must set `QWEN_API_KEY` in `config/.env` before continuing.

- [ ] **Step 2: Build ground truth JSON files (idempotent — safe to re-run)**

Run: `python -m loop gt-build`
Expected stdout contains: `[gt-build] 写出 11 份 JSON → .../ground_truth/truth_table`
Expected: `ground_truth/truth_table/{1..11}.json` all present and non-empty.

- [ ] **Step 3: Run the full v1 round (this is slow: ~50 min)**

Run: `python -m loop round --prompt v1`
Expected stdout: two stanzas, first `[run] version=v1 run_id=YYYYMMDD_HHMMSS`, then `[score] overall: P=... R=... F1=... tp=... fp=... fn=...`.
Note the printed `run_id` — call it `$RUN1` for the steps below.

Tip if the network is flaky: run in background with `python -m loop round --prompt v1 > /tmp/v1-round.log 2>&1 &` and tail `/tmp/v1-round.log`.

- [ ] **Step 4: Verify eval.json shape against spec §4.4**

Run (replace `<RUN1>` with the value printed in Step 3):
```bash
python - <<'PY'
import json, sys
from pathlib import Path
run = sorted(Path("result/v1").iterdir())[-1].name
data = json.loads(Path(f"result/v1/{run}/eval.json").read_text())
o = data["overall"]
assert data["prompt_version"] == "v1", data["prompt_version"]
assert data["n_images"] == 11, data["n_images"]
assert 0.0 < o["f1"] < 1.0, f"f1 out of (0,1): {o['f1']}"
assert o["tp"] + o["fp"] > 0, "no predictions at all"
assert o["tp"] + o["fn"] > 0, "no ground truth at all"
assert len(data["images"]) == 11
for img in data["images"]:
    s = img["scores"]
    d = img["diff"]
    assert len(d["tp"]) == s["tp"], (img["image"], "tp mismatch")
    assert len(d["fp"]) == s["fp"], (img["image"], "fp mismatch")
    assert len(d["fn"]) == s["fn"], (img["image"], "fn mismatch")
print("OK", run, o)
PY
```
Expected: prints `OK <run_id> {'precision': ..., 'recall': ..., 'f1': ..., 'tp': ..., 'fp': ..., 'fn': ...}` with no assertion error.

- [ ] **Step 5: Commit the baseline run**

```bash
git add result/v1/<RUN1>/
git commit -m "data(v1): full 11-image baseline round $(date +%Y-%m-%d)"
```

Note: `result/` may be gitignored. If `git add` produces "ignored by .gitignore", that's intentional — skip the commit and just note the `run_id` for Task 3.

---

## Task 3: Frontend smoke test on port 5050

**Files:**
- Modify (only if a defect is found): `frontend/app.py` or `frontend/static/app.js`

**Background:** User reports "前端页面打不开 一直在转圈" on port 5050. The most likely causes are (a) the server is on a different port than the browser tab, (b) `/api/runs` is fine but `/api/eval/...` returns 404 because the user's run dir has `raw.json` but no `eval.json` (the JS then sits in the "加载中" state), or (c) actual JS error. Diagnose by curl first, then browser. Do NOT redesign the frontend — that is a separate spec (the user hinted at a redesign during the previous brainstorm; treat that as out of scope here).

- [ ] **Step 1: Start the server on port 5050 in the background**

Run:
```bash
source venv/bin/activate
nohup python -m loop serve --port 5050 > /tmp/loop-serve.log 2>&1 &
echo $! > /tmp/loop-serve.pid
sleep 2
```
Expected: `/tmp/loop-serve.log` contains `* Running on http://127.0.0.1:5050`.

- [ ] **Step 2: Curl `/api/runs` and assert v1 is listed**

Run:
```bash
curl -fsS http://127.0.0.1:5050/api/runs | python -m json.tool
```
Expected: JSON array containing at least one `{"version": "v1", "runs": [...]}` with the run_ids from Task 2 present.

- [ ] **Step 3: Curl `/api/eval/v1/<RUN1>` and assert it returns the eval.json**

Replace `<RUN1>` with the run_id from Task 2 Step 3:
```bash
curl -fsS http://127.0.0.1:5050/api/eval/v1/<RUN1> | python -m json.tool | head -20
```
Expected: JSON with `prompt_version`, `overall`, `images` keys (matches spec §4.4).
If HTTP 404: that run has no `eval.json` — pick a run that does (`ls result/v1/*/eval.json`).

- [ ] **Step 4: Curl one image and assert it streams a PNG**

```bash
IMAGE=$(curl -fsS http://127.0.0.1:5050/api/eval/v1/<RUN1> | python -c 'import json,sys; print(json.load(sys.stdin)["images"][0]["image"])')
curl -fsS -o /tmp/img-check.png "http://127.0.0.1:5050/img/$IMAGE"
file /tmp/img-check.png
```
Expected: `file` output contains `PNG image data`.

- [ ] **Step 5: Open in a browser and verify the UI**

User action: open `http://127.0.0.1:5050/` in a browser. Confirm:
1. Sidebar shows `v1` with at least one run timestamp.
2. Clicking a run loads overall metrics (F1 / Precision / Recall / TP/FP/FN) and 11 image cards.
3. Clicking an image card expands to show the PNG + two tables (Predicted / Ground Truth).
4. Diff coloring works: TP rows green, FP rows red, FN rows gray (CSS classes `.tp`, `.fp`, `.fn` in `frontend/static/style.css`).

If any of these fail, capture the browser console error and the failing curl in `/tmp/frontend-debug.log`, then fix the minimal defect (do NOT redesign). After fixing:

```bash
git add frontend/
git commit -m "fix(frontend): <one-line description of the defect>"
```

- [ ] **Step 6: Stop the server**

```bash
kill $(cat /tmp/loop-serve.pid) && rm /tmp/loop-serve.pid
```

---

## Task 4: Run refiner end-to-end on v1

**Files:**
- Create: `refiner/drafts/v2.prompt.md` (overwrites any existing file with the same name)

**Background:** `loop refine --prompt v1` calls `next_version("v1") → "v2"` and writes `refiner/drafts/v2.prompt.md`. The hand-curated `prompts/v2/` is untouched (refiner only writes to `refiner/drafts/`). This task hits the Anthropic API — requires `ANTHROPIC_API_KEY` in `config/.env` (already present per user; do NOT echo or commit it). Costs Anthropic tokens.

- [ ] **Step 1: Pre-flight: confirm Anthropic key is loaded**

Run:
```bash
source venv/bin/activate && python -c "from config import settings; import os; k=os.environ.get('ANTHROPIC_API_KEY',''); print('OK len', len(k)) if k.startswith('sk-') else print('MISSING or wrong format')"
```
Expected: `OK len <number>`. If `MISSING`: stop — user must put a real `sk-...` key in `config/.env`. Do not print the key.

- [ ] **Step 2: Run the refiner against the latest v1 run**

Run: `python -m loop refine --prompt v1`
Expected stdout: `[refine] draft → /home/chenxinyu/cl/test/refiner/drafts/v2.prompt.md`.

- [ ] **Step 3: Assert the draft exists, is non-trivial, and references real failures**

Run:
```bash
python - <<'PY'
from pathlib import Path
p = Path("refiner/drafts/v2.prompt.md")
assert p.exists(), p
text = p.read_text(encoding="utf-8")
assert len(text) > 500, f"draft suspiciously short: {len(text)} chars"
# Refiner is told to react to FP/FN cases; the draft should mention at least one concrete signal
hints = ["FP", "FN", "Heater", "LED", "Connector", "Device_Type", "device_type"]
found = [h for h in hints if h in text]
assert found, f"draft references no failure signals; sample: {text[:300]!r}"
print("OK", len(text), "chars; signals:", found)
PY
```
Expected: prints `OK <n> chars; signals: [...]` with no assertion error.

- [ ] **Step 4: Commit the draft**

```bash
git add refiner/drafts/v2.prompt.md
git commit -m "data(refiner): first v1→v2 refiner draft"
```

(Same gitignore caveat as Task 2 Step 5 — skip the commit if `refiner/drafts/` is ignored.)

---

## Task 5: End-to-end v2 round and frontend comparison

**Files:**
- Create: `result/v2/<new_run_id>/{raw,eval}.json`

**Background:** Verifies spec §8.5 — that v2 closes the same loop and the frontend can show v1 and v2 side by side. Depends on Task 1 (v2 meta.yaml schema) only — Tasks 2, 3, 4 don't need to be done first, but you do need at least one v1 run for the side-by-side comparison in Step 4. Same time/cost profile as Task 2.

- [ ] **Step 1: Sanity check the schema is loadable**

Run:
```bash
source venv/bin/activate && python -c "from prompts.loader import load_meta; m=load_meta('v2'); print('schema:', m['output_schema']); print('normalize:', m['normalize'])"
```
Expected: prints both blocks as Python dicts. If `KeyError`: Task 1 was not completed correctly.

- [ ] **Step 2: Run the full v2 round (slow)**

Run: `python -m loop round --prompt v2`
Expected stdout: `[run] version=v2 run_id=...` followed by `[score] overall: P=... R=... F1=... tp=... fp=... fn=...`. Note the printed `run_id` — call it `$RUN2`.

- [ ] **Step 3: Verify v2 eval.json shape (same assertions as Task 2 Step 4, version=v2)**

Run:
```bash
python - <<'PY'
import json
from pathlib import Path
run = sorted(Path("result/v2").iterdir())[-1].name
data = json.loads(Path(f"result/v2/{run}/eval.json").read_text())
o = data["overall"]
assert data["prompt_version"] == "v2", data["prompt_version"]
assert data["n_images"] == 11, data["n_images"]
assert 0.0 <= o["f1"] <= 1.0, f"f1 out of [0,1]: {o['f1']}"
assert len(data["images"]) == 11
for img in data["images"]:
    s = img["scores"]
    d = img["diff"]
    assert len(d["tp"]) == s["tp"], (img["image"], "tp mismatch")
    assert len(d["fp"]) == s["fp"], (img["image"], "fp mismatch")
    assert len(d["fn"]) == s["fn"], (img["image"], "fn mismatch")
print("OK", run, o)
PY
```
Expected: `OK <run_id> {...}` with no assertion error. `f1` may legitimately be 0 if v2 outputs are wildly off — that is a prompt issue, not a scorer issue, so 0 is acceptable here as long as the structure is valid.

- [ ] **Step 4: Verify the frontend shows v1 and v2 in the sidebar**

Run:
```bash
source venv/bin/activate
nohup python -m loop serve --port 5050 > /tmp/loop-serve.log 2>&1 &
echo $! > /tmp/loop-serve.pid
sleep 2
curl -fsS http://127.0.0.1:5050/api/runs | python -m json.tool
```
Expected: JSON array containing BOTH `{"version": "v2", "runs": [...]}` AND `{"version": "v1", "runs": [...]}`, v2 listed first (sidebar sorts reverse).

User action: open `http://127.0.0.1:5050/`, click v2 → newest run → confirm 11 image cards render with diff coloring. Then click v1 → confirm it still renders.

- [ ] **Step 5: Stop the server**

```bash
kill $(cat /tmp/loop-serve.pid) && rm /tmp/loop-serve.pid
```

- [ ] **Step 6: Commit the v2 baseline run**

```bash
git add result/v2/
git commit -m "data(v2): first end-to-end v2 round $(date +%Y-%m-%d)"
```

(Gitignore caveat applies.)

---

## Out of scope (do NOT implement here)

- Frontend redesign (prompt-version selector, in-browser prompt display, per-version changelog panel, image zoom). User mentioned these in the prior brainstorming session; they need their own spec under `docs/superpowers/specs/` before planning.
- Refiner version-number bug: `next_version("v1") → "v2"` while spec §5.1 says `max(list_versions()) + 1` (would yield `v3` here). Not blocking — the draft goes to `refiner/drafts/` and does not collide with `prompts/v2/`. If you want to fix it, write a separate plan citing spec §5.1.
- Migration of historical `result/time_0/`, `result/time1/`, `result/time_2/`, `result/time3/`, `result/time4/` directories. Spec §3 explicitly says "保留为历史，不迁移".
