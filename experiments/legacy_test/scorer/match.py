"""行级匹配 + F1 计算的纯逻辑模块。

scorer 的核心算法层：不感知文件 I/O、不感知 prompt 版本，只做字符串规范化
和按 canonical key 的贪心一对一匹配。
"""
from __future__ import annotations

import re

# canonical 列名顺序固定（与 ground_truth/N.json 对齐）
CANONICAL_FIELDS: list[str] = [
    "ECU_Type",
    "Interface",
    "Device_Type",
    "Connector",
    "Index",
]

# 用于 strip_parens：匹配半角 / 全角括号及其内容
_PAREN_RE = re.compile(r"[\(（][^\)）]*[\)）]")
_WS_RE = re.compile(r"\s+")


def normalize_value(v: str, opts: dict) -> str:
    """按 opts 中的开关规范化单个字符串字段。

    顺序：strip_parens → trim → collapse_ws → case_insensitive。
    任一开关缺失或为 False 即跳过该步。None / 非字符串输入按空串处理。
    """
    if v is None:
        return ""
    s = str(v)

    # 顺序与 spec 一致：trim → collapse_ws → strip_parens → case_insensitive
    if opts.get("trim"):
        s = s.strip()
    if opts.get("collapse_ws"):
        s = _WS_RE.sub(" ", s)
    if opts.get("strip_parens"):
        s = _PAREN_RE.sub("", s)
        # 去括号后可能产生多余空白 / 两端空白，做一次轻清理（仅当对应开关开了）
        if opts.get("collapse_ws"):
            s = _WS_RE.sub(" ", s)
        if opts.get("trim"):
            s = s.strip()
    if opts.get("case_insensitive"):
        s = s.lower()
    return s


def row_key(row: dict, fields: list[str], opts: dict) -> str:
    """把一行 5 个 canonical 字段经 normalize 后拼成可比较的 key。"""
    parts = [normalize_value(row.get(f, ""), opts) for f in fields]
    return "".join(parts)  # 不可能出现在正常字段里的分隔符


def compare(predicted: list[dict], gt: list[dict], opts: dict) -> dict:
    """贪心一对一匹配 predicted 与 gt，算 P/R/F1。

    返回结构详见 spec §4.4 的 diff 字段定义。
    """
    fields = CANONICAL_FIELDS

    gt_keys = [row_key(r, fields, opts) for r in gt]
    consumed: list[bool] = [False] * len(gt)

    tp_list: list[dict] = []
    fp_list: list[dict] = []

    for p in predicted:
        k = row_key(p, fields, opts)
        matched_idx = None
        for i, gk in enumerate(gt_keys):
            if not consumed[i] and gk == k:
                matched_idx = i
                break
        if matched_idx is not None:
            consumed[matched_idx] = True
            tp_list.append({"row": p, "matched_gt_idx": matched_idx})
        else:
            fp_list.append({"row": p, "reason": "no GT match"})

    fn_list = [
        {"row": gt[i], "missed_by_model": True}
        for i, used in enumerate(consumed)
        if not used
    ]

    tp = len(tp_list)
    fp = len(fp_list)
    fn = len(fn_list)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )

    return {
        "tp": tp_list,
        "fp": fp_list,
        "fn": fn_list,
        "scores": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "tp": tp,
            "fp": fp,
            "fn": fn,
        },
    }
