"""Markdown parser for CPM_DeviceIndexAssignment.

Builds a {(ecu, connector, pin): index} dictionary from the markdown table.
The markdown is dumped from Polarion wiki; tables look like:

    Interface | Device Type | Index | DCU
    ---|---|---|---
    350 mA | SPIA | 0 |  reserved
    1 | X304 B1 & B2
    2 | X304 B3 & B4

Each data row is split on '|' and right-aligned to the header (rows that
omit leading Interface/DeviceType columns are very common).
"""
import logging
import re

log = logging.getLogger(__name__)

# Words that appear in the connector column but are NOT real connectors.
_NON_CONNECTOR = {
    "", "reserved", "on board", "onboard", "na", "n/a",
}


def _is_non_connector(cell):
    s = (cell or "").strip().lower()
    if s in _NON_CONNECTOR:
        return True
    if s.startswith("on board"):
        return True
    if s.startswith("onboard"):
        return True
    return False


# Match X<digits> followed optionally by _<digits> (CPM-style explicit pin).
_RE_X_WITH_UNDERSCORE = re.compile(r"^\*?(X\d+)_(\d+)$")
# Match X<digits>_<digits>-<digits>-... (CPM compact: X16_2-3-4-5)
_RE_X_RANGE = re.compile(r"^\*?(X\d+)_([\d\-]+)$")
# Plain X<digits>
_RE_X = re.compile(r"^\*?(X\d+)$")
# Bare B<digit> token (B-pin label following an X-code).
_RE_B = re.compile(r"^B(\d+)$", re.IGNORECASE)
# Bare digit token (also a pin label following an X-code).
_RE_DIGIT = re.compile(r"^\d+$")


def parse_connector_tokens(cell):
    """Parse a connector-column cell into [(connector, pin)] entries.

    Examples:
        "X205"           -> [("X205", None)]
        "X209,X210"      -> [("X209", None), ("X210", None)]
        "X304 B1 & B2"   -> [("X304", 1), ("X304", 2)]
        "X305 B1 B2"     -> [("X305", 1), ("X305", 2)]
        "X19_7"          -> [("X19", 7)]
        "*X16_2-3-4-5"   -> [("X16", 2), ("X16", 3), ("X16", 4), ("X16", 5)]
        "reserved"       -> []
        ""               -> []
    """
    if _is_non_connector(cell):
        return []
    text = cell.strip()
    # Drop parenthetical annotations like " (ext.range)" or " (Hopper Flap)".
    text = re.sub(r"\(.*?\)", " ", text)
    # Strip trailing/leading asterisks.
    text = text.replace("*", " ")
    # Split first on commas — each comma-separated piece is its own X-group.
    pieces = [p.strip() for p in text.split(",") if p.strip()]
    out = []
    for piece in pieces:
        out.extend(_parse_one_piece(piece))
    # Dedup while preserving order.
    seen = set()
    uniq = []
    for entry in out:
        if entry in seen:
            continue
        seen.add(entry)
        uniq.append(entry)
    return uniq


def _parse_one_piece(piece):
    """Parse a single piece like 'X304 B1 & B2' or 'X16_2-3-4-5' or 'X205'."""
    # Normalize separators: '&' and '/' act as space.
    s = piece.replace("&", " ").replace("/", " ").strip()
    if not s:
        return []
    tokens = s.split()
    if not tokens:
        return []

    # Walk tokens. First X-token starts a connector; subsequent B<n> or bare
    # digits attach as pins. A new X-token resets the current connector.
    out = []
    cur_conn = None
    for tok in tokens:
        m_under = _RE_X_WITH_UNDERSCORE.match(tok)
        m_range = _RE_X_RANGE.match(tok)
        m_x = _RE_X.match(tok)
        m_b = _RE_B.match(tok)
        m_d = _RE_DIGIT.match(tok)

        if m_under:
            out.append((m_under.group(1), int(m_under.group(2))))
            cur_conn = None
            continue
        if m_range and "-" in m_range.group(2):
            conn = m_range.group(1)
            for n in m_range.group(2).split("-"):
                if n.isdigit():
                    out.append((conn, int(n)))
            cur_conn = None
            continue
        if m_x:
            cur_conn = m_x.group(1)
            out.append((cur_conn, None))
            continue
        if m_b and cur_conn is not None:
            # Replace any pin=None placeholder we just appended for cur_conn.
            if out and out[-1] == (cur_conn, None):
                out.pop()
            out.append((cur_conn, int(m_b.group(1))))
            continue
        if m_d and cur_conn is not None:
            if out and out[-1] == (cur_conn, None):
                out.pop()
            out.append((cur_conn, int(m_d.group(1))))
            continue
        # Unknown token — leave loop in current state; downstream lookup will
        # see whatever we've collected.
    return out


# -- Table extraction ------------------------------------------------------

_RE_SECTION = re.compile(r"^### +\d+ +(.+?)\s*$")
# Polarion sub-section: '#### 7.1 ...' or '##### 7.1.5 Vacuum Pump'
_RE_SUBSECTION = re.compile(r"^#{4,6} +[\d.]+ +(.+?)\s*$")
_RE_HEADER_SEP = re.compile(r"^\s*---\s*(\|\s*---\s*)+$")


def _section_ecu(title):
    """Map section title -> primary ECU key.

    '### 7 DCU MCU'   -> 'DCU'
    '### 9 UP CM'     -> 'UP'
    '### 10 IWS CM'   -> 'IWS'
    '### 6 HEU'       -> 'HEU'
    '### 5 PUMU'      -> 'PuMu'    (pipeline uses 'PuMu' display)
    '### 11 (IR)...'  -> None (ignored)
    """
    first = (title or "").split()[0]
    if first == "PUMU":
        return "PuMu"
    if first.startswith("("):
        return None
    return first


def _strip_cells(cells):
    return [c.strip() for c in cells]


def _split_row(line):
    # Strip markdown's trailing two-space line break and bordering spaces.
    s = line.rstrip()
    # Some lines start with '|' (border-style); some don't.
    return s.split("|")


def _is_data_separator(line):
    return _RE_HEADER_SEP.match(line) is not None


def _classify_header(cells):
    """Return (index_col_idx, [(ecu_name, col_idx)]) or None if not a table header.

    Detects:
      - 'Interface | Device Type | Index | DCU'        -> ecu_name from section
      - 'Interface | Index | UP Connector | Component' -> ecu_name from section
      - 'Interface | Device Type | Index | CPM5 Series | CP210 | EA110 | ...'
                                                       -> each trailing col is its own ECU
    Returns None if header lacks an 'Index' column.
    """
    norm = [c.strip() for c in cells]
    idx_pos = None
    for i, c in enumerate(norm):
        if c.lower() == "index":
            idx_pos = i
            break
    if idx_pos is None:
        return None
    return idx_pos, norm


def _right_align(cells, header_len):
    """Right-align a row's cells to a header with header_len columns.

    Rows often omit leading Interface/DeviceType cells. We pad on the left
    with empties until len(cells) == header_len, but only if len(cells) <
    header_len. If equal, return as-is. If more, return as-is.
    """
    if len(cells) >= header_len:
        return cells
    return [""] * (header_len - len(cells)) + cells


# Detect a "device class" qualifier appearing in the first column of a
# data row (e.g. "350 mA", "700 mA", "12V", "230V/200W"). These rows
# split one polarion interface section into multiple disambiguation
# groups that share (ecu, conn, pin) but carry different indices.
# Plain interface names like "LED" or "Heater" must NOT match.
_RE_DEVICE_CLASS = re.compile(
    r"\d\s*(?:m\s*a|a|v|w)\b",
    re.IGNORECASE,
)


def _extract_device_class(first_cell):
    """Return a normalized device_class string or None.

    Triggers when the cell contains a token like '350 mA', '5A', '12V',
    '6W' (digit immediately followed — possibly across whitespace — by
    an electrical-unit suffix). Returns the original text trimmed so the
    matcher in query.py can substring-compare after normalization.
    """
    s = (first_cell or "").strip()
    if not s:
        return None
    if _RE_DEVICE_CLASS.search(s):
        return s
    return None


def _emit_from_row(table, header, idx_pos, ecu_cols, raw_cells,
                   polarion_iface, device_class):
    """Update `table` with entries from one data row.

    ecu_cols: list of (ecu_name, col_idx) pairs.
    polarion_iface: nearest enclosing sub-section title (or None) — used as
    a disambiguation hint when the same (ecu, conn, pin) appears under
    multiple interface sections (e.g. X310 B1 B2 lives under both
    'Vacuum Pump' and 'Heater Unit').
    device_class: sticky qualifier from the row's first column (e.g. '350 mA')
    or None — used to split same-pin candidates within a single section.
    """
    cells = _right_align(_strip_cells(raw_cells), len(header))
    index_str = cells[idx_pos].strip() if idx_pos < len(cells) else ""
    if not index_str or not _RE_DIGIT.match(index_str):
        return
    for ecu_name, col_idx in ecu_cols:
        if col_idx >= len(cells):
            continue
        conn_cell = cells[col_idx]
        for conn, pin in parse_connector_tokens(conn_cell):
            key = (ecu_name, conn, pin)
            candidates = table.setdefault(key, [])
            entry = (polarion_iface, index_str, device_class)
            # Skip exact duplicates (same iface + same index + same class) —
            # keeps the candidate list tight when a row is parsed twice.
            if entry in candidates:
                continue
            candidates.append(entry)


def _build_ecu_cols(header_cells, idx_pos, section_ecu):
    """Choose which columns are 'connector' columns and what ECU they map to.

    Rules:
      - if exactly one column to the right of Index and its name == section_ecu
        (case-insensitive) or contains 'Connector' -> single ECU = section_ecu.
      - if 2+ columns to the right, each is its own ECU (CPM-style).
        ECU name = first whitespace-separated token of the column header
        (so 'CPM5 Series' -> 'CPM5').
    """
    right = header_cells[idx_pos + 1:]
    if not right:
        return []
    if len(right) == 1:
        if section_ecu is None:
            return []
        return [(section_ecu, idx_pos + 1)]
    # Multiple columns. Heuristic: if exactly one column has 'Connector' in
    # its name, treat that as THE connector column (UP CM / IWS CM style)
    # mapped to section_ecu; otherwise each column is its own ECU.
    conn_idxs = [i for i, c in enumerate(right) if "connector" in c.lower()]
    if len(conn_idxs) == 1 and section_ecu is not None:
        return [(section_ecu, idx_pos + 1 + conn_idxs[0])]
    out = []
    for i, c in enumerate(right):
        name = c.strip().split()[0] if c.strip() else ""
        if not name:
            continue
        out.append((name, idx_pos + 1 + i))
    return out


def parse_index_table(md_text):
    """Top-level parser: markdown text -> {(ecu, conn, pin): [(iface, index)]}.

    Each value is the list of candidate (polarion_interface, index) pairs in
    parse order. The same (ecu, conn, pin) can legitimately appear in
    multiple interface sub-sections (e.g. X310 B1 B2 in both 'Vacuum Pump'
    and 'Heater Unit') — callers use `query.lookup(..., interface=...)` to
    disambiguate.
    """
    table = {}
    lines = md_text.splitlines()
    cur_section_ecu = None
    cur_iface = None
    i = 0
    while i < len(lines):
        line = lines[i]
        m_sec = _RE_SECTION.match(line)
        if m_sec:
            cur_section_ecu = _section_ecu(m_sec.group(1))
            cur_iface = None
            i += 1
            continue
        m_sub = _RE_SUBSECTION.match(line)
        if m_sub:
            cur_iface = m_sub.group(1).strip()
            i += 1
            continue
        # Look for a table header (line with '|') immediately followed by a
        # '---|---|...' separator line.
        if "|" in line and i + 1 < len(lines) and _is_data_separator(lines[i + 1]):
            raw_header = _split_row(line)
            # Drop empty leading/trailing cells from border-style headers
            # ONLY when both ends are empty (so we don't break headers that
            # legitimately start without '|').
            header = [c.strip() for c in raw_header]
            # Pure border trim: if first cell empty and last cell empty, drop both.
            while header and header[0] == "":
                header.pop(0)
            while header and header[-1] == "":
                header.pop()
            classified = _classify_header(header)
            if classified is None:
                i += 2
                continue
            idx_pos, header_norm = classified
            ecu_cols = _build_ecu_cols(header_norm, idx_pos, cur_section_ecu)
            # Scan data rows until next heading, next table, or @@SECT marker.
            # Blank lines and lines without '|' (wrapped Interface labels) are
            # skipped silently rather than ending the table.
            # device_class is sticky within one table and reset at each header.
            cur_device_class = None
            j = i + 2
            while j < len(lines):
                dline = lines[j]
                stripped = dline.strip()
                if stripped.startswith("###") or stripped.startswith("@@SECT"):
                    break
                # Next table header detected (a line with '|' followed by ---|).
                if ("|" in dline and j + 1 < len(lines)
                        and _is_data_separator(lines[j + 1])):
                    break
                if "|" not in dline:
                    j += 1
                    continue
                cells = _split_row(dline)
                if cells and cells[0].strip() == "":
                    cells = cells[1:]
                if cells and cells[-1].strip() == "":
                    cells = cells[:-1]
                if not cells:
                    j += 1
                    continue
                # Sticky device_class: a row whose first column carries a
                # power/current/voltage token (e.g. '350 mA') sets it for
                # itself and subsequent rows until the table ends or another
                # such row overrides it.
                first = cells[0].strip() if cells else ""
                dc = _extract_device_class(first)
                if dc is not None:
                    cur_device_class = dc
                _emit_from_row(table, header_norm, idx_pos, ecu_cols,
                               cells, cur_iface, cur_device_class)
                j += 1
            i = j
            continue
        i += 1
    return table
