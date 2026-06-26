"""Flask 前端 —— 消费 result/vN/{run}/eval.json 做可视化。

路由：
  GET /                         首页 (Jinja2 骨架，数据靠下面 API 拉)
  GET /api/runs                 扫描 result/v*/，返回 [{"version", "runs": [...]}]
  GET /api/eval/<version>/<run> 直吐 eval.json；不存在 → 404
  GET /img/<filename>           从 pdf_processor/archived/ 静态发送

依赖注入：create_app(result_dir=..., archived_dir=...) 便于测试覆盖。
"""
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import yaml
from flask import Flask, abort, jsonify, render_template, request, send_from_directory

_VERSION_RE = re.compile(r"^v[0-9]+(\.[0-9]+)?$")


def _default_paths():
    """延迟解析默认路径：优先 config.settings；缺依赖时回落到约定相对路径。"""
    try:
        from config import settings
        return Path(settings.TEST_RESULTS_DIR), Path(settings.ARCHIVED_IMAGES_DIR)
    except Exception:
        root = Path(__file__).resolve().parent.parent
        return root / "result", root / "pdf_processor" / "archived"


def _read_sidecar_for_stem(stem: str, result_dirs: list[Path]) -> dict | None:
    """在多个 result_dirs 里找 <stem>.result.json，取 mtime 最新的那份解析返回。

    Returns:
        None  —— 所有目录都没找到
        dict —— 成功解析的 JSON 内容；若解析失败返回 {"_parse_error": str(e)}
    """
    candidates = []
    for d in result_dirs:
        p = d / f"{stem}.result.json"
        if p.exists():
            candidates.append(p)
    if not candidates:
        return None
    chosen = max(candidates, key=lambda p: p.stat().st_mtime)
    try:
        return json.loads(chosen.read_text(encoding="utf-8"))
    except Exception as e:
        return {"_parse_error": str(e)}


def create_app(result_dir=None, archived_dir=None,
               crops_image_dir=None, crops_masked_image_dir=None,
               crops_result_dir=None, crops_spec_dir=None,
               crops_qwen_result_dir=None, crops_claude_result_dir=None):
    """Flask app factory。

    Args:
        result_dir: result 根目录，默认 settings.TEST_RESULTS_DIR
        archived_dir: archived 图片目录，默认 settings.ARCHIVED_IMAGES_DIR
        crops_image_dir / crops_masked_image_dir / crops_result_dir / crops_spec_dir:
            /crops 用到的四个目录，仅测试覆盖时注入；缺省时落到 PROJECT_ROOT 下约定路径。
    """
    app = Flask(__name__)

    if result_dir is None or archived_dir is None:
        default_result, default_archived = _default_paths()
    else:
        default_result = default_archived = None

    app.config["RESULT_DIR"] = Path(result_dir) if result_dir else default_result
    app.config["ARCHIVED_DIR"] = Path(archived_dir) if archived_dir else default_archived
    # /crops 相关四个目录（None 时下面用 PROJECT_ROOT 兜底）
    app.config["CROPS_IMAGE_DIR"] = crops_image_dir
    app.config["CROPS_MASKED_IMAGE_DIR"] = crops_masked_image_dir
    app.config["CROPS_RESULT_DIR"] = crops_result_dir
    app.config["CROPS_SPEC_DIR"] = crops_spec_dir
    app.config["CROPS_QWEN_RESULT_DIR"] = crops_qwen_result_dir
    app.config["CROPS_CLAUDE_RESULT_DIR"] = crops_claude_result_dir

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/runs")
    def api_runs():
        root = app.config["RESULT_DIR"]
        out = []
        if not root.exists():
            return jsonify(out)

        # 只看 result/v* 子目录
        for version_dir in sorted(root.iterdir(), reverse=True):
            if not version_dir.is_dir():
                continue
            if not version_dir.name.startswith("v"):
                continue
            runs = []
            for run_dir in sorted(version_dir.iterdir(), reverse=True):
                if not run_dir.is_dir():
                    continue
                runs.append(run_dir.name)
            if runs:
                out.append({"version": version_dir.name, "runs": runs})
        return jsonify(out)

    @app.route("/api/eval/<version>/<run>")
    def api_eval(version, run):
        # 防越权：strip 掉路径分隔符
        if "/" in version or "/" in run or ".." in version or ".." in run:
            abort(400)
        root = app.config["RESULT_DIR"]
        eval_path = root / version / run / "eval.json"
        if not eval_path.exists():
            abort(404)
        # 直接读文件原文返回（避免 dict round-trip 改变 key 顺序）
        return app.response_class(
            eval_path.read_text(encoding="utf-8"),
            mimetype="application/json",
        )

    @app.route("/img/<path:filename>")
    def img(filename):
        archived = app.config["ARCHIVED_DIR"]
        # PDF 跑链路写出的 image 字段是 .pdf,但 archived 实际只有同名 .png;
        # 当请求文件不存在时尝试用 .png 替换扩展名,这样新旧 raw.json 都能渲染。
        if not (archived / filename).exists() and filename.lower().endswith(".pdf"):
            png_name = filename[:-4] + ".png"
            if (archived / png_name).exists():
                filename = png_name
        return send_from_directory(str(archived), filename)

    # ============ Frontend v2 新增路由 ============

    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    PROMPTS_DIR = PROJECT_ROOT / "prompts"
    LOCK_PATH = app.config["RESULT_DIR"] / ".running"

    def _safe_version(v: str) -> bool:
        return bool(_VERSION_RE.match(v))

    def _check_image_range(spec: str) -> None:
        """校验 image_range 语法 + 是否落在真实 archived 目录范围内,失败抛 ValueError/FileNotFoundError。"""
        from loop.run import parse_image_range
        archived = app.config["ARCHIVED_DIR"]
        real_imgs = sorted(archived.glob("*.png")) if archived.exists() else []
        if not real_imgs:
            # archived 不存在时只验语法,不能验范围
            real_imgs = [Path(f"{i}_x.png") for i in range(1, 1000)]
        parse_image_range(spec, real_imgs)

    @app.route("/api/prompt/<version>")
    def api_prompt(version):
        if not _safe_version(version):
            abort(400)
        pdir = PROMPTS_DIR / version
        pmd = pdir / "prompt.md"
        myml = pdir / "meta.yaml"
        if not pmd.exists():
            abort(404)
        meta = {}
        if myml.exists():
            try:
                meta = yaml.safe_load(myml.read_text(encoding="utf-8")) or {}
            except Exception:
                meta = {"_parse_error": True}
        return jsonify({
            "prompt_md": pmd.read_text(encoding="utf-8"),
            "meta": meta,
        })

    def _parse_front_matter(text: str) -> tuple[dict, str]:
        """识别 '--- ... ---' 开头的 YAML front-matter,返回 (meta_dict, body)。"""
        if not text.startswith("---\n"):
            return {}, text
        end = text.find("\n---\n", 4)
        if end < 0:
            return {}, text
        fm = text[4:end]
        body = text[end + 5:]
        try:
            meta = yaml.safe_load(fm) or {}
        except Exception:
            meta = {}
        return meta, body

    @app.route("/api/draft/<version>")
    def api_draft(version):
        if not _safe_version(version):
            abort(400)
        vdir = app.config["RESULT_DIR"] / version
        if not vdir.exists():
            abort(404)
        runs = sorted((d.name for d in vdir.iterdir() if d.is_dir()), reverse=True)
        for rid in runs:
            dp = vdir / rid / "refiner_draft.md"
            if dp.exists():
                txt = dp.read_text(encoding="utf-8")
                meta, body = _parse_front_matter(txt)
                return jsonify({
                    "draft_md": body,
                    "changes": meta.get("changes", []) if isinstance(meta, dict) else [],
                    "base": meta.get("base") if isinstance(meta, dict) else None,
                    "run_id": rid,
                })
        abort(404)

    @app.route("/api/status")
    def api_status():
        if not LOCK_PATH.exists():
            return jsonify({"state": "idle"})
        holder = LOCK_PATH.read_text(encoding="utf-8").strip()
        if "/" not in holder:
            return jsonify({"state": "idle"})
        ver, rid = holder.split("/", 1)
        sp = app.config["RESULT_DIR"] / ver / rid / "status.json"
        if not sp.exists():
            return jsonify({"state": "idle"})
        try:
            return app.response_class(
                sp.read_text(encoding="utf-8"),
                mimetype="application/json",
            )
        except Exception:
            return jsonify({"state": "idle"})

    @app.route("/api/run", methods=["POST"])
    def api_run():
        data = request.get_json(silent=True) or {}
        version = data.get("version", "")
        prompt_text = data.get("prompt_text", "")
        changes = data.get("changes", [])
        image_range = data.get("image_range", "")
        base_version = data.get("base_version", "")

        # 版本号校验放最前(路径穿越/格式防御)
        if not _safe_version(version):
            return jsonify({"error": "版本号格式错(应为 v<数字>)"}), 400
        if image_range:
            try:
                _check_image_range(image_range)
            except (ValueError, FileNotFoundError) as e:
                return jsonify({"error": f"image_range 错: {e}"}), 400
        if (PROMPTS_DIR / version).exists():
            return jsonify({"error": f"版本 {version} 已存在,请换号"}), 400
        if not prompt_text.strip():
            return jsonify({"error": "prompt_text 为空"}), 400
        if not isinstance(changes, list):
            return jsonify({"error": "changes 应为列表"}), 400
        if base_version and not _safe_version(base_version):
            return jsonify({"error": "base_version 格式错"}), 400

        # 锁检查
        if LOCK_PATH.exists():
            holder = LOCK_PATH.read_text(encoding="utf-8").strip()
            return jsonify({"error": "已有 run 在跑", "running": holder}), 409

        # 写 prompts/<v>/{prompt.md, meta.yaml}
        new_dir = PROMPTS_DIR / version
        new_dir.mkdir(parents=True, exist_ok=False)
        (new_dir / "prompt.md").write_text(prompt_text, encoding="utf-8")

        # output_schema / normalize 继承 base
        base_meta = {}
        if base_version:
            bmp = PROMPTS_DIR / base_version / "meta.yaml"
            if bmp.exists():
                try:
                    base_meta = yaml.safe_load(bmp.read_text(encoding="utf-8")) or {}
                except Exception:
                    base_meta = {}

        new_meta = {
            "name": version,
            "date": date.today().isoformat(),
            "base": base_version or None,
            "author": "frontend",
            "notes": "",
            "changes": changes,
            "output_schema": base_meta.get("output_schema", {}),
            "normalize": base_meta.get("normalize", {}),
        }
        (new_dir / "meta.yaml").write_text(
            yaml.safe_dump(new_meta, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        # 起 subprocess 跑 loop round
        cmd = [sys.executable, "-m", "loop", "round", "--prompt", version]
        if image_range:
            cmd += ["--only", image_range]
        # detached:不阻塞 Flask
        subprocess.Popen(cmd, cwd=str(PROJECT_ROOT),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)

        return jsonify({"version": version, "started": True}), 201

    @app.route("/api/cleanup", methods=["POST"])
    def api_cleanup():
        """清残留锁。仅在 status 显示 error / 无对应 status.json 时允许。"""
        if not LOCK_PATH.exists():
            return jsonify({"error": "无锁需清理"}), 400
        holder = LOCK_PATH.read_text(encoding="utf-8").strip()
        if "/" in holder:
            ver, rid = holder.split("/", 1)
        else:
            ver, rid = holder, ""
        sp = app.config["RESULT_DIR"] / ver / rid / "status.json" if rid else None
        if sp and sp.exists():
            try:
                d = json.loads(sp.read_text(encoding="utf-8"))
                if d.get("state") == "running":
                    return jsonify({"error": "仍在运行中,拒绝清理"}), 400
            except Exception:
                pass
        LOCK_PATH.unlink(missing_ok=True)
        return jsonify({"cleaned": True})

    # ============ /crops 裁块预览（无 GT，仅展示图 + 模型输出） ============
    # 分工：
    #   image/         裁块源图（crop.py 产物）
    #   image_masked/  遮挡后裁块图（mask.py 产物，可选）
    #   mask_specs/    遮挡坐标 JSON（可选）
    #   output/        识别 sidecar (.result.json)
    CROPS_IMAGE_DIR = Path(app.config.get("CROPS_IMAGE_DIR") or
                           (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "image"))
    CROPS_MASKED_IMAGE_DIR = Path(app.config.get("CROPS_MASKED_IMAGE_DIR") or
                                  (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "image_masked"))
    CROPS_RESULT_DIR = Path(app.config.get("CROPS_RESULT_DIR") or
                            (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output"))
    CROPS_SPEC_DIR = Path(app.config.get("CROPS_SPEC_DIR") or
                          (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "mask_specs"))
    CROPS_QWEN_RESULT_DIR = Path(app.config.get("CROPS_QWEN_RESULT_DIR") or
                                 (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output" / "qwen"))
    CROPS_CLAUDE_RESULT_DIR = Path(app.config.get("CROPS_CLAUDE_RESULT_DIR") or
                                   (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output" / "claude"))

    @app.route("/crops")
    def crops_page():
        return render_template("crops.html",
                               api_sheets_url="/api/sheets",
                               backend_label="Qwen",
                               other_page_url="/crops_claude",
                               other_page_text="切到 Claude 视图")

    @app.route("/crops_claude")
    def crops_claude_page():
        return render_template("crops.html",
                               api_sheets_url="/api/sheets_claude",
                               backend_label="Claude",
                               other_page_url="/crops",
                               other_page_text="切到 Qwen 视图")

    # GT 目录(供 /api/crops 与 /api/masked 共用)
    GT_TRUTH_DIR = PROJECT_ROOT / "ground_truth" / "truth_table"

    def _load_gt_for_stem(stem: str):
        """根据 stem 解析 sheet_id 与可能的 interface 过滤,返回 (sheet_id, gt_dict|None)。

        stem 格式约定:
          - "<N>_<interface>"        -> sheet_id=N,interface 与 GT 已知 interface 严格相等时过滤
          - "<N>_<其他>"             -> sheet_id=N,interface 不匹配则展示全部行
          - 首段非数字                -> 返回 (None, None)
        """
        parts = stem.split("_", 1)
        if not parts[0].isdigit():
            return None, None
        sheet_id = parts[0]
        iface_part = parts[1] if len(parts) > 1 else ""
        gtf = GT_TRUTH_DIR / f"{sheet_id}.json"
        if not gtf.exists():
            return sheet_id, None
        try:
            gt_full = json.loads(gtf.read_text(encoding="utf-8"))
        except Exception as e:
            return sheet_id, {"_parse_error": str(e)}
        rows = gt_full.get("rows", []) or []
        known_ifaces = {(r.get("Interface") or "").strip() for r in rows}
        if iface_part and iface_part in known_ifaces:
            filtered = [r for r in rows if (r.get("Interface") or "").strip() == iface_part]
            return sheet_id, {**gt_full, "rows": filtered, "filter_interface": iface_part}
        return sheet_id, {**gt_full, "filter_interface": None}

    def _api_crops_impl(result_dirs: list[Path]):
        # 同时枚举 image/ 和 image_masked/，按 stem 取并集
        raw_map = {}
        if CROPS_IMAGE_DIR.exists():
            for png in CROPS_IMAGE_DIR.glob("*.png"):
                raw_map[png.stem] = png.name
        masked_map = {}
        if CROPS_MASKED_IMAGE_DIR.exists():
            for png in CROPS_MASKED_IMAGE_DIR.glob("*.png"):
                masked_map[png.stem] = png.name

        items = []
        for stem in sorted(set(raw_map) | set(masked_map)):
            result = _read_sidecar_for_stem(stem, result_dirs)

            raw_name = raw_map.get(stem)
            masked_name = masked_map.get(stem)
            image_url = f"/crops/image/{raw_name}" if raw_name else None
            masked_image_url = (f"/crops/image_masked/{masked_name}"
                                if masked_name else None)

            spec_file = CROPS_SPEC_DIR / (stem + ".json")
            mask_rect_count = 0
            if spec_file.exists():
                try:
                    sd = json.loads(spec_file.read_text(encoding="utf-8"))
                    mask_rect_count = len(sd.get("rects") or [])
                except Exception:
                    mask_rect_count = 0

            sheet_id, gt = _load_gt_for_stem(stem)
            items.append({
                "name": stem,
                "image_url": image_url,
                "masked_image_url": masked_image_url,
                "mask_rect_count": mask_rect_count,
                "result": result,
                "sheet_id": sheet_id,
                "gt": gt,
            })
        return jsonify(items)

    @app.route("/api/crops")
    def api_crops():
        return _api_crops_impl([CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR])

    def _api_sheets_impl(result_dirs: list[Path]):
        """按 stem 首段数字聚合，把同一序号下所有 crop 的模型输出 union 起来。"""
        if not CROPS_IMAGE_DIR.exists():
            return jsonify([])

        by_sheet: dict[str, list[str]] = {}
        for png in CROPS_IMAGE_DIR.glob("*.png"):
            stem = png.stem
            parts = stem.split("_", 1)
            if not parts[0].isdigit():
                continue
            by_sheet.setdefault(parts[0], []).append(stem)

        items = []
        for sid in sorted(by_sheet.keys(), key=int):
            crops_info = []
            predicted_rows = []
            for stem in sorted(by_sheet[sid]):
                result = _read_sidecar_for_stem(stem, result_dirs)

                crops_info.append({
                    "name": stem,
                    "image_url": f"/crops/image/{stem}.png",
                    "result": result,
                })

                if result and not result.get("_parse_error"):
                    parsed = result.get("parsed_data") or {}
                    rows = parsed.get("interfaces")
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, dict):
                                predicted_rows.append({**row, "_source": stem})

            truth = None
            gt_path = GT_TRUTH_DIR / f"{sid}.json"
            if gt_path.exists():
                try:
                    truth = json.loads(gt_path.read_text(encoding="utf-8"))
                except Exception as e:
                    truth = {"_parse_error": str(e)}

            items.append({
                "sheet_id": sid,
                "truth": truth,
                "crops": crops_info,
                "predicted_rows": predicted_rows,
            })
        return jsonify(items)

    @app.route("/api/sheets")
    def api_sheets():
        return _api_sheets_impl([CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR])

    @app.route("/crops/image/<path:filename>")
    def crops_image(filename):
        if "/" in filename or ".." in filename:
            abort(400)
        return send_from_directory(str(CROPS_IMAGE_DIR), filename)

    @app.route("/crops/image_masked/<path:filename>")
    def crops_image_masked(filename):
        if "/" in filename or ".." in filename:
            abort(400)
        return send_from_directory(str(CROPS_MASKED_IMAGE_DIR), filename)

    # ============ /masked 遮挡图实验结果展示 ============
    # 分工：
    #   pdf_processor/cropped_image/image_masked/   遮挡后图像（mask.py 产物或人工放入）
    #   pdf_processor/cropped_image/output/         test_recognize.py 产物 sidecar
    #   ground_truth/truth_table/<N>.json           xlsx 转出的真值（按文件名首段数字匹配）
    # GT_TRUTH_DIR 已在上方 /api/crops 区块声明,此处共用

    @app.route("/masked")
    def masked_page():
        return render_template("masked.html",
                               api_masked_url="/api/masked",
                               backend_label="Qwen",
                               other_page_url="/masked_claude",
                               other_page_text="切到 Claude 视图")

    @app.route("/masked_claude")
    def masked_claude_page():
        return render_template("masked.html",
                               api_masked_url="/api/masked_claude",
                               backend_label="Claude",
                               other_page_url="/masked",
                               other_page_text="切到 Qwen 视图")

    def _api_masked_impl(result_dirs: list[Path]):
        items = []
        if not CROPS_MASKED_IMAGE_DIR.exists():
            return jsonify(items)
        for png in sorted(CROPS_MASKED_IMAGE_DIR.glob("*.png")):
            stem = png.stem
            result = _read_sidecar_for_stem(stem, result_dirs)

            sheet_id = stem.split("_", 1)[0]
            gt = None
            if sheet_id.isdigit():
                gtf = GT_TRUTH_DIR / f"{sheet_id}.json"
                if gtf.exists():
                    try:
                        gt = json.loads(gtf.read_text(encoding="utf-8"))
                    except Exception as e:
                        gt = {"_parse_error": str(e)}

            items.append({
                "name": stem,
                "image_url": f"/crops/image_masked/{png.name}",
                "sheet_id": sheet_id if sheet_id.isdigit() else None,
                "result": result,
                "gt": gt,
            })
        return jsonify(items)

    @app.route("/api/masked")
    def api_masked():
        return _api_masked_impl([CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR])

    @app.route("/api/crops_claude")
    def api_crops_claude():
        return _api_crops_impl([CROPS_CLAUDE_RESULT_DIR])

    @app.route("/api/sheets_claude")
    def api_sheets_claude():
        return _api_sheets_impl([CROPS_CLAUDE_RESULT_DIR])

    @app.route("/api/masked_claude")
    def api_masked_claude():
        return _api_masked_impl([CROPS_CLAUDE_RESULT_DIR])

    # ============ /probes 能力探针结果展示 ============
    # 分工：
    #   capability_probing/results/        各类 probe_*.py 产物 (run_id 命名的 json)
    #   过滤约定：文件名以 'x304_pin_count.' 开头时识别为 X304 探针，按图分组
    PROBES_RESULTS_DIR = PROJECT_ROOT / "capability_probing" / "results"

    @app.route("/probes")
    def probes_page():
        return render_template("probes.html")

    @app.route("/api/probes")
    def api_probes():
        items = []
        if PROBES_RESULTS_DIR.exists():
            for jf in sorted(PROBES_RESULTS_DIR.glob("x304_pin_count.*.json"),
                             reverse=True):
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                except Exception as e:
                    items.append({"file_name": jf.name, "_parse_error": str(e)})
                    continue
                img_name = data.get("image") or ""
                image_url = (f"/crops/image/{img_name}"
                             if img_name else None)
                items.append({
                    "file_name": jf.name,
                    "run_id": data.get("run_id"),
                    "image": img_name,
                    "image_url": image_url,
                    "connector": data.get("connector"),
                    "prompt": data.get("prompt"),
                    "response_text": data.get("response_text"),
                    "reasoning_text": data.get("reasoning_text"),
                    "api_success": data.get("api_success"),
                    "api_error": data.get("api_error"),
                })
        return jsonify(items)

    # ============ /probes-raw X304 原图直送探针结果展示 ============
    # 分工：
    #   capability_probing/results/x304_raw.*.json  probe_x304_raw_input.py 产物
    #     （客户端 optimize=False + 临时抬高 MAX_PIXELS 的"原图直送"链路）
    #   pdf_processor/cropped_image/image/          原图（与 probe.image 同名 png）
    @app.route("/probes-raw")
    def probes_raw_page():
        return render_template("probes_raw.html")

    @app.route("/api/probes-raw")
    def api_probes_raw():
        items = []
        if PROBES_RESULTS_DIR.exists():
            for jf in sorted(PROBES_RESULTS_DIR.glob("x304_raw.*.json"),
                             reverse=True):
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                except Exception as e:
                    items.append({"file_name": jf.name, "_parse_error": str(e)})
                    continue
                img_name = data.get("image") or ""
                image_url = (f"/crops/image/{img_name}"
                             if img_name else None)
                items.append({
                    "file_name": jf.name,
                    "run_id": data.get("run_id"),
                    "image": img_name,
                    "image_url": image_url,
                    "image_size": data.get("image_size"),
                    "connector": data.get("connector"),
                    "bypass": data.get("bypass"),
                    "prompt": data.get("prompt"),
                    "response_text": data.get("response_text"),
                    "reasoning_text": data.get("reasoning_text"),
                    "api_success": data.get("api_success"),
                    "api_error": data.get("api_error"),
                })
        return jsonify(items)

    # ============ /sigle 单接口追线实验展示 ============
    # 分工：
    #   sigle_interface/output/        run.py 产物 sidecar (<stem>.<side>_<N>.result.json)
    #   sigle_interface/ground_truth/  人工标注 GT (<stem>.<side>_<N>.json)
    #   pdf_processor/cropped_image/image/        原图（与 sidecar 同名 png）
    #   pdf_processor/cropped_image/image_masked/ 遮挡图
    SIGLE_OUTPUT_DIR = PROJECT_ROOT / "sigle_interface" / "output"
    SIGLE_GT_DIR = PROJECT_ROOT / "sigle_interface" / "ground_truth"

    @app.route("/sigle")
    def sigle_page():
        return render_template("sigle.html")

    @app.route("/api/sigle")
    def api_sigle():
        items = []
        if SIGLE_OUTPUT_DIR.exists():
            for sidecar in sorted(SIGLE_OUTPUT_DIR.glob("*.result.json")):
                try:
                    data = json.loads(sidecar.read_text(encoding="utf-8"))
                except Exception as e:
                    items.append({"name": sidecar.name, "_parse_error": str(e)})
                    continue

                # GT 文件名规则：<stem>.<side>_<N>.json（去掉 .result）
                gt_key = sidecar.name.replace(".result.json", ".json")
                gt_path = SIGLE_GT_DIR / gt_key
                ground_truth = None
                if gt_path.exists():
                    try:
                        ground_truth = json.loads(gt_path.read_text(encoding="utf-8"))
                    except Exception as e:
                        ground_truth = {"_parse_error": str(e)}

                # 图片 URL 复用 /crops 链路
                img_name = data.get("image") or ""
                src = data.get("image_source") or "raw"
                image_url = None
                if img_name:
                    if src == "masked":
                        image_url = f"/crops/image_masked/{img_name}"
                    else:
                        image_url = f"/crops/image/{img_name}"

                items.append({
                    "sidecar_name": sidecar.name,
                    "image": img_name,
                    "image_source": src,
                    "image_url": image_url,
                    "side": data.get("side"),
                    "n": data.get("n"),
                    "interface_name": data.get("interface_name"),
                    "prompt_version": data.get("prompt_version"),
                    "model": data.get("model"),
                    "ran_at": data.get("ran_at"),
                    "elapsed_seconds": data.get("elapsed_seconds"),
                    "overall_success": data.get("overall_success"),
                    "validation_error": data.get("validation_error"),
                    "api_error": data.get("api_error"),
                    "parsed_data": data.get("parsed_data"),
                    "reasoning": data.get("reasoning"),
                    "ground_truth": ground_truth,
                })
        return jsonify(items)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(port=5000, debug=True)
