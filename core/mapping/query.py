"""Public lookup API for polarion device-index data.

Lazy-loads (or refreshes) the parsed table from the local cache and answers
`lookup(ecu_display, connector)` queries.
"""
import json
import logging
import os
import re
import time

from core.mapping import polarion_client
from core.mapping import parser as _parser

log = logging.getLogger(__name__)

_MAPPING_DIR = os.path.dirname(os.path.abspath(__file__))
_CACHE_DIR = os.path.join(_MAPPING_DIR, ".cache")
_SESSION_PATH = os.path.join(_CACHE_DIR, "session.json")
_PARSED_PATH = os.path.join(_CACHE_DIR, "parsed_index.json")
_DOC_KEYWORD = "CPM_DeviceIndexAssignment"
_DOC_DIR = os.path.join(_CACHE_DIR, _DOC_KEYWORD)
_MD_PATH = os.path.join(_DOC_DIR, _DOC_KEYWORD + ".md")

# How long to trust the cached markdown without re-downloading (24h).
_CACHE_MAX_AGE_S = 24 * 3600

_TABLE = None  # in-process cache: dict {(ecu, conn, pin): index}

# Last refresh outcome: error string (or None when last refresh succeeded /
# never ran) and the wall-clock time of the last attempt.
_LAST_REFRESH_ERROR = None
_LAST_REFRESH_AT = None


def last_refresh_error():
    """Return (error_str_or_None, last_attempt_epoch_or_None)."""
    return _LAST_REFRESH_ERROR, _LAST_REFRESH_AT

# Bump when the persisted parsed_index.json layout changes so stale caches
# from older parser versions are discarded automatically.
_PARSED_FORMAT_VERSION = 2


# -- normalization ---------------------------------------------------------


def normalize_ecu(ecu_display):
    """Map pipeline ecu_display (e.g. 'HEU CM (RC)') to a polarion ECU key."""
    s = (ecu_display or "").strip()
    if not s:
        return ""
    if s.startswith("HEU"):
        return "HEU"
    if s in ("DCU", "MCU") or s.startswith("DCU") or s.startswith("MCU"):
        return "DCU"
    if s.startswith("PuMu") or s.startswith("PUMU"):
        return "PuMu"
    if s.startswith("IWS"):
        return "IWS"
    if s.startswith("UP"):
        return "UP"
    return s


_RE_CONN_PIN = re.compile(r"^(X\d+)_(\d+)$")


def parse_connector(c):
    """'X205_3' -> ('X205', 3); 'X205' -> ('X205', None)."""
    s = (c or "").strip()
    m = _RE_CONN_PIN.match(s)
    if m:
        return (m.group(1), int(m.group(2)))
    return (s, None)


# Words ignored when comparing interface labels.
_IFACE_STOP = {"the", "a", "of", "and", "or", "for", "to", "in", "on",
               "with", "unit"}


def _iface_fuzzy_match(pipeline_iface, polarion_iface):
    """Loose match between a pipeline-side interface label and a polarion
    sub-section title. Intentionally permissive — see project decisions:
    interface is a disambiguation hint, not a strict filter."""
    a = (pipeline_iface or "").lower().strip()
    b = (polarion_iface or "").lower().strip()
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    ta = {t for t in re.split(r"\W+", a) if t and t not in _IFACE_STOP}
    tb = {t for t in re.split(r"\W+", b) if t and t not in _IFACE_STOP}
    return bool(ta & tb)


# -- cache management ------------------------------------------------------


def _md_is_fresh():
    if not os.path.isfile(_MD_PATH):
        return False
    age = time.time() - os.path.getmtime(_MD_PATH)
    return age < _CACHE_MAX_AGE_S


def _session_is_valid():
    if not os.path.isfile(_SESSION_PATH):
        return None
    try:
        with open(_SESSION_PATH) as f:
            d = json.load(f)
    except Exception:
        return None
    if not isinstance(d, dict) or "token" not in d or "expires_at" not in d:
        return None
    if time.time() >= float(d["expires_at"]) - 60:
        return None
    return d["token"]


def _save_session(token, ttl):
    os.makedirs(_CACHE_DIR, exist_ok=True)
    with open(_SESSION_PATH, "w") as f:
        json.dump({"token": token, "expires_at": time.time() + ttl}, f)


def refresh_cache():
    """Hit polarion, download the doc, extract, parse, persist."""
    global _TABLE, _LAST_REFRESH_ERROR, _LAST_REFRESH_AT
    _LAST_REFRESH_AT = time.time()
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        token = _session_is_valid()
        if token is None:
            token, ttl = polarion_client.login()
            _save_session(token, ttl)
        md_path = polarion_client.download_devindex_doc(
            token, _CACHE_DIR, keyword=_DOC_KEYWORD)
        log.info("polarion markdown saved to %s", md_path)
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        table = _parser.parse_index_table(md_text)
        _persist_parsed(table)
    except Exception as e:
        _LAST_REFRESH_ERROR = str(e)
        raise
    _LAST_REFRESH_ERROR = None
    _TABLE = table
    return table


def _persist_parsed(table):
    # JSON can't have tuple keys; serialize as
    #   {"version": N,
    #    "rows": [[ecu, conn, pin, [[iface, index, device_class], ...]], ...]}
    rows = [[k[0], k[1], k[2], [list(c) for c in v]] for k, v in table.items()]
    rows.sort(key=lambda r: (r[0], r[1], r[2] if r[2] is not None else -1))
    payload = {"version": _PARSED_FORMAT_VERSION, "rows": rows}
    with open(_PARSED_PATH, "w") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


def _load_parsed():
    if not os.path.isfile(_PARSED_PATH):
        return None
    try:
        with open(_PARSED_PATH) as f:
            data = json.load(f)
    except Exception:
        return None
    # Reject pre-versioned (list-only) caches and any older format version —
    # they lack device_class and would silently break disambiguation.
    if not isinstance(data, dict):
        return None
    if data.get("version") != _PARSED_FORMAT_VERSION:
        return None
    rows = data.get("rows") or []
    table = {}
    for row in rows:
        ecu, conn, pin = row[0], row[1], row[2]
        payload = row[3]
        cands = []
        for p in payload:
            iface = p[0] if len(p) > 0 else None
            idx = p[1] if len(p) > 1 else ""
            dc = p[2] if len(p) > 2 else None
            cands.append((iface, idx, dc))
        table[(ecu, conn, pin)] = cands
    return table


def _get_table():
    global _TABLE
    if _TABLE is not None:
        return _TABLE
    # Try parsed cache first; if stale or missing, fall back to re-parsing md;
    # if md is missing, refresh from polarion.
    if _md_is_fresh():
        parsed = _load_parsed()
        if parsed is not None:
            _TABLE = parsed
            return _TABLE
        if os.path.isfile(_MD_PATH):
            with open(_MD_PATH, encoding="utf-8") as f:
                _TABLE = _parser.parse_index_table(f.read())
            _persist_parsed(_TABLE)
            return _TABLE
    _TABLE = refresh_cache()
    return _TABLE


# Tokens like '350ma', '12v', '6w', '1.5w' inside a device_type string.
_RE_DEVICE_CLASS_TOKEN = re.compile(
    r"\d+(?:\.\d+)?\s*(?:ma|a|v|w)",
    re.IGNORECASE,
)


def _normalize_class(s):
    """Lowercase + collapse whitespace; '350 mA' -> '350ma'."""
    if not s:
        return ""
    return re.sub(r"\s+", "", s).lower()


def _device_class_tokens(device_type):
    """Extract normalized tokens like {'350ma', '1w'} from a device_type str."""
    if not device_type:
        return set()
    out = set()
    for m in _RE_DEVICE_CLASS_TOKEN.finditer(device_type):
        out.add(_normalize_class(m.group(0)))
    return out


def _filter_by_device_class(candidates, device_type):
    """Keep candidates whose device_class matches a token in device_type.

    Returns the filtered list. If the input has no class info on any
    candidate, or device_type yields no class tokens, returns the input
    unchanged so the caller can fall back to interface fuzzy matching.
    """
    tokens = _device_class_tokens(device_type)
    if not tokens:
        return candidates
    classes_present = [c for c in candidates if c[2]]
    if not classes_present:
        return candidates
    filtered = []
    for cand in candidates:
        cls_norm = _normalize_class(cand[2])
        if not cls_norm:
            continue
        for tok in tokens:
            if tok in cls_norm or cls_norm in tok:
                filtered.append(cand)
                break
    return filtered


def _pick(candidates, pipeline_iface, device_type, ecu, conn, pin):
    """Apply the disambiguation rules:
      - 1 candidate           -> return its index (ignore interface/class)
      - N candidates, with    -> filter by device_class first; if narrowed
        device_class info        to exactly 1, return it; otherwise fall
                                 through to interface fuzzy match
      - N candidates          -> if pipeline_iface fuzzy-matches one
                                 polarion_iface, return that; else try
                                 device_type fuzzy against polarion_iface
                                 (e.g. 'Rotary valve' -> Valve section);
                                 otherwise fall back to first + warn.
    """
    if not candidates:
        return ""
    if len(candidates) == 1:
        return candidates[0][1]
    pool = candidates
    narrowed = _filter_by_device_class(candidates, device_type)
    if 0 < len(narrowed) < len(candidates):
        if len(narrowed) == 1:
            return narrowed[0][1]
        pool = narrowed
    if pipeline_iface:
        for cand in pool:
            if _iface_fuzzy_match(pipeline_iface, cand[0]):
                return cand[1]
    # Last-chance disambiguation: use pipeline device_type as a pseudo-iface
    # against polarion sub-section titles. Catches X307 'Rotary valve' -> Valve
    # when pipeline_iface ('Step motor control') has no token overlap.
    if device_type:
        for cand in pool:
            if _iface_fuzzy_match(device_type, cand[0]):
                return cand[1]
    log.warning(
        "polarion ambiguous for (%s, %s, %s) iface=%r device_type=%r; %d candidates %r, used first",
        ecu, conn, pin, pipeline_iface, device_type, len(pool),
        [(c[0], c[1], c[2]) for c in pool])
    return pool[0][1]


def lookup(ecu_display, connector, interface=None, device_type=None):
    """Return the polarion index string for (ECU, connector[, interface[, device_type]]).

    `interface` is an optional disambiguation hint used when the same
    physical pin appears under multiple polarion sub-sections (e.g. X310 B1
    in both 'Vacuum Pump' and 'Heater Unit').
    `device_type` is an optional disambiguation hint used when one
    polarion sub-section splits the same pin across multiple device-class
    groups (e.g. DCU X304 B1 under LED 350 mA vs LED 700 mA). The matcher
    extracts unit tokens like '350mA' / '12V' / '6W' from device_type and
    substring-matches them against the candidate's device_class.
    A single candidate is always returned directly.
    """
    ecu = normalize_ecu(ecu_display)
    conn, pin = parse_connector(connector)
    if not ecu or not conn:
        return ""
    table = _get_table()
    if pin is not None:
        cands = table.get((ecu, conn, pin))
        if cands:
            return _pick(cands, interface, device_type, ecu, conn, pin)
    cands = table.get((ecu, conn, None))
    if cands:
        return _pick(cands, interface, device_type, ecu, conn, None)
    return ""
