import pytest
from backend.config import Settings, load_settings, _load_env_file


@pytest.fixture
def no_env_file(monkeypatch, tmp_path):
    """Point DCU_ENV_FILE at a nonexistent path so load_settings() never
    picks up the real (gitignored) repo-root .env during these tests."""
    monkeypatch.setenv("DCU_ENV_FILE", str(tmp_path / "absent.env"))


def test_defaults(no_env_file, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    for k in ("DCU_PDF_CONCURRENCY", "DCU_PIN_CONCURRENCY", "DCU_QUEUE_MAX",
             "DCU_JOB_TTL_DAYS", "DCU_STUCK_TIMEOUT_S", "DCU_MAX_PDF_MB",
             "DCU_BATCH_MAX", "DCU_STARTUP_GRACE_S",
             "DCU_LOG_LEVEL", "REDIS_URL"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings()
    assert s.pdf_concurrency == 3
    assert s.pin_concurrency == 4
    assert s.queue_max == 30                # 改：50 → 30，1.7h max wait
    assert s.job_ttl_days == 7
    assert s.stuck_timeout_s == 1500        # 改：600 → 1500，覆盖 200-pin PDF
    assert s.max_pdf_mb == 50
    assert s.batch_max == 10                # 新增：单 batch 上限
    assert s.startup_grace_s == 30          # 新增：lifespan grace
    assert s.redis_url == "redis://localhost:6379/0"


def test_override_from_env(no_env_file, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_PDF_CONCURRENCY", "5")
    monkeypatch.setenv("DCU_QUEUE_MAX", "100")
    s = load_settings()
    assert s.pdf_concurrency == 5
    assert s.queue_max == 100


def test_missing_required_raises(no_env_file, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    with pytest.raises(RuntimeError) as ei:
        load_settings()
    assert "ANTHROPIC_AUTH_TOKEN" in str(ei.value)


def test_int_invalid_raises(no_env_file, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_PDF_CONCURRENCY", "abc")
    with pytest.raises(RuntimeError) as ei:
        load_settings()
    assert "DCU_PDF_CONCURRENCY" in str(ei.value)
    assert "abc" in str(ei.value)


def test_load_env_file_loads(monkeypatch, tmp_path):
    env = tmp_path / "my.env"
    env.write_text(
        "# a comment\n"
        "\n"
        "POLARION_USERNAME=alice\n"
        'POLARION_TOKEN="quoted-token"\n'
        "NO_EQUALS_LINE\n"
        "  SPACED_KEY  =  spaced_val  \n"
    )
    monkeypatch.setenv("DCU_ENV_FILE", str(env))
    for k in ("POLARION_USERNAME", "POLARION_TOKEN", "SPACED_KEY",
              "NO_EQUALS_LINE"):
        monkeypatch.delenv(k, raising=False)

    _load_env_file()

    import os
    assert os.environ["POLARION_USERNAME"] == "alice"
    assert os.environ["POLARION_TOKEN"] == "quoted-token"  # quotes stripped
    assert os.environ["SPACED_KEY"] == "spaced_val"
    assert "NO_EQUALS_LINE" not in os.environ


def test_load_env_file_existing_env_wins(monkeypatch, tmp_path):
    env = tmp_path / "my.env"
    env.write_text("POLARION_USERNAME=from_file\n")
    monkeypatch.setenv("DCU_ENV_FILE", str(env))
    monkeypatch.setenv("POLARION_USERNAME", "from_env")

    _load_env_file()

    import os
    assert os.environ["POLARION_USERNAME"] == "from_env"


def test_load_env_file_missing_is_silent(monkeypatch, tmp_path):
    monkeypatch.setenv("DCU_ENV_FILE", str(tmp_path / "does_not_exist.env"))
    _load_env_file()  # must not raise
