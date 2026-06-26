"""Unit tests for polarion_client.token_expiry_info JWT decoding."""
import base64
import json
import time

from core.mapping import polarion_client


def _make_jwt(exp):
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    payload_raw = json.dumps({"exp": exp}).encode()
    payload = base64.urlsafe_b64encode(payload_raw).rstrip(b"=").decode()
    return f"{header}.{payload}.sig"


def test_token_expiry_not_expired(monkeypatch):
    exp = int(time.time()) + 10 * 86400
    monkeypatch.setenv("POLARION_TOKEN", _make_jwt(exp))
    info = polarion_client.token_expiry_info()
    assert info is not None
    assert info["expired"] is False
    assert info["expires_at"] == exp
    assert 9 <= info["days_remaining"] <= 10


def test_token_expiry_expired(monkeypatch):
    exp = int(time.time()) - 3 * 86400
    monkeypatch.setenv("POLARION_TOKEN", _make_jwt(exp))
    info = polarion_client.token_expiry_info()
    assert info is not None
    assert info["expired"] is True
    assert info["days_remaining"] < 0


def test_token_expiry_no_token(monkeypatch):
    monkeypatch.delenv("POLARION_TOKEN", raising=False)
    assert polarion_client.token_expiry_info() is None


def test_token_expiry_undecodable(monkeypatch):
    monkeypatch.setenv("POLARION_TOKEN", "not-a-jwt")
    assert polarion_client.token_expiry_info() is None
