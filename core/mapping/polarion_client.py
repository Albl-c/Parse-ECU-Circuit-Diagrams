"""HTTP client for the Polarion proxy (URL set via POLARION_PROXY_URL).

Endpoints (relative to POLARION_PROXY_URL):
    POST /api/login                       -> {"session_token": ...}
    GET  /api/documents?filter=<kw>       -> SSE: event document data: {...}
    POST /api/download   body {"uris":..} -> SSE: event done data: {"download_id":...}
    GET  /api/download/<id>               -> application/zip

The proxy uses Server-Sent Events for list and download. We block-read the
stream and pick out the last event of interest.
"""
import base64
import io
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

log = logging.getLogger(__name__)

# Set via env vars: POLARION_PROXY_URL / POLARION_PROJECT_ID.
# DOC_KEYWORD is the title of the device-index document inside the project.
DEFAULT_PROXY_URL = ""
DEFAULT_PROJECT_ID = ""
DEFAULT_DOC_KEYWORD = "CPM_DeviceIndexAssignment"

# Download poll: proxy SSE may hold the connection 1-2 minutes.
DOWNLOAD_TIMEOUT_S = 240
LIST_TIMEOUT_S = 60
LOGIN_TIMEOUT_S = 30
FETCH_TIMEOUT_S = 120


class PolarionError(RuntimeError):
    pass


def _proxy_url():
    return os.environ.get("POLARION_PROXY_URL", DEFAULT_PROXY_URL).rstrip("/")


def _project_id():
    return os.environ.get("POLARION_PROJECT_ID", DEFAULT_PROJECT_ID)


def _require(name):
    v = os.environ.get(name)
    if not v:
        raise PolarionError(
            "missing env var %s (need POLARION_USERNAME and POLARION_TOKEN)" % name)
    return v


def _request(method, path, body=None, headers=None, timeout=60):
    url = _proxy_url() + path
    data = None
    hdrs = {"User-Agent": "dcu-wiring-extract/0.1 polarion-client"}
    if headers:
        hdrs.update(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        msg = e.read(1024).decode("utf-8", errors="replace") if e.fp else ""
        raise PolarionError("%s %s -> %s: %s" % (method, path, e.code, msg))


def token_expiry_info():
    """Decode the JWT in POLARION_TOKEN and report its expiry.

    Returns {"expires_at": int, "days_remaining": int, "expired": bool} or
    None when there is no token or it cannot be decoded. Never raises.
    """
    token = os.environ.get("POLARION_TOKEN")
    if not token:
        return None
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return None
        payload_b64 = parts[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        exp = int(payload["exp"])
    except Exception:
        return None
    now = time.time()
    return {
        "expires_at": exp,
        "days_remaining": int((exp - now) // 86400),
        "expired": now >= exp,
    }


def login():
    """POST /api/login -> session_token (str)."""
    username = _require("POLARION_USERNAME")
    token = _require("POLARION_TOKEN")
    body = {
        "username": username,
        "token": token,
        "project_id": _project_id(),
    }
    log.info("polarion login user=%s project=%s", username, _project_id())
    resp = _request("POST", "/api/login", body=body, timeout=LOGIN_TIMEOUT_S)
    payload = json.loads(resp.read().decode("utf-8"))
    if "session_token" not in payload:
        raise PolarionError("login response missing session_token: %r" % payload)
    return payload["session_token"], int(payload.get("session_ttl", 28800))


def _iter_sse(resp, timeout_deadline):
    """Yield (event, data_dict_or_text) tuples from an SSE response."""
    buf_event = None
    buf_data_lines = []
    while True:
        if time.time() > timeout_deadline:
            raise PolarionError("SSE timeout")
        line = resp.readline()
        if not line:
            break
        line = line.decode("utf-8", errors="replace").rstrip("\r\n")
        if line == "":
            if buf_event or buf_data_lines:
                raw = "\n".join(buf_data_lines)
                try:
                    parsed = json.loads(raw) if raw else None
                except ValueError:
                    parsed = raw
                yield (buf_event, parsed)
            buf_event = None
            buf_data_lines = []
            continue
        if line.startswith("event:"):
            buf_event = line[len("event:"):].strip()
        elif line.startswith("data:"):
            buf_data_lines.append(line[len("data:"):].strip())


def list_documents(session_token, keyword):
    """GET /api/documents?filter=<keyword> -> list of {title, uri, updatedDate}."""
    qs = urllib.parse.urlencode({"filter": keyword})
    resp = _request("GET", "/api/documents?" + qs,
                    headers={"authorization": session_token},
                    timeout=LIST_TIMEOUT_S)
    deadline = time.time() + LIST_TIMEOUT_S
    docs = []
    for event, payload in _iter_sse(resp, deadline):
        if event == "document" and isinstance(payload, dict):
            docs.append(payload)
        elif event == "done":
            break
    return docs


def request_download(session_token, uri):
    """POST /api/download -> download_id (str). Blocks until SSE done."""
    resp = _request("POST", "/api/download",
                    body={"uris": [uri]},
                    headers={"authorization": session_token},
                    timeout=DOWNLOAD_TIMEOUT_S)
    deadline = time.time() + DOWNLOAD_TIMEOUT_S
    last_done = None
    for event, payload in _iter_sse(resp, deadline):
        if event == "done":
            last_done = payload
            break
    if not last_done or not isinstance(last_done, dict):
        raise PolarionError("download stream finished without done event")
    if "download_id" not in last_done:
        raise PolarionError("done event missing download_id: %r" % last_done)
    return last_done["download_id"]


def fetch_zip_bytes(session_token, download_id):
    """GET /api/download/<id> -> bytes."""
    resp = _request("GET", "/api/download/" + urllib.parse.quote(download_id),
                    headers={"authorization": session_token},
                    timeout=FETCH_TIMEOUT_S)
    return resp.read()


def extract_zip(zip_bytes, dest_dir):
    """Extract zip to dest_dir. Returns list of extracted member paths."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        zf.extractall(dest_dir)
        return zf.namelist()


def download_devindex_doc(session_token, dest_dir,
                          keyword=DEFAULT_DOC_KEYWORD):
    """Full flow: list -> pick exact match -> download -> fetch zip -> extract.

    Returns the path (str) to the extracted markdown file inside dest_dir.
    """
    docs = list_documents(session_token, keyword)
    if not docs:
        raise PolarionError("no documents matched keyword %r" % keyword)
    chosen = None
    for d in docs:
        if d.get("title") == keyword:
            chosen = d
            break
    if chosen is None:
        chosen = docs[0]
    log.info("polarion picked doc: %s (%s)", chosen.get("title"), chosen.get("uri"))

    download_id = request_download(session_token, chosen["uri"])
    log.info("polarion download_id=%s", download_id)
    zip_bytes = fetch_zip_bytes(session_token, download_id)

    os.makedirs(dest_dir, exist_ok=True)
    zip_path = os.path.join(dest_dir, "polarion_devindex.zip")
    with open(zip_path, "wb") as f:
        f.write(zip_bytes)

    names = extract_zip(zip_bytes, dest_dir)
    md_path = None
    for n in names:
        if n.endswith(".md"):
            cand = os.path.join(dest_dir, n)
            if md_path is None or keyword in n:
                md_path = cand
    if md_path is None:
        raise PolarionError("zip had no .md file: %r" % names)
    return md_path
