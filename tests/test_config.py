"""Phase 4: central configuration. No database or Redis needed."""
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend import config
from backend.config import Settings

ROOT = Path(__file__).resolve().parent.parent
GOOD_SECRET = "x" * 40
GOOD_DB = "postgresql://postgres:s3cretpw@localhost:5434/rbi_db"


@pytest.fixture
def env(monkeypatch):
    """A clean environment containing only what we set."""
    for name in list(Settings.model_fields) + ["SMTP_PASSWORD", "ALGORIYHM"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SECRET_KEY", GOOD_SECRET)
    monkeypatch.setenv("DATABASE_URL", GOOD_DB)
    return monkeypatch


def build(**kw):
    return Settings(_env_file=None, **kw)          # never read a real .env in tests


# ------------------------------------------------------------ defaults + required
def test_minimal_valid_environment_uses_safe_defaults(env):
    s = build()
    assert s.ACCESS_TOKEN_EXPIRE_MINUTES == 60
    assert s.BCRYPT_ROUNDS == 12
    assert s.REDIS_URL.get_secret_value() == "redis://localhost:6380/0"
    assert s.FRAUD_ENABLED is True and s.FRAUD_VELOCITY_LIMIT == 3
    assert s.DB_POOL_SIZE + s.DB_MAX_OVERFLOW >= 40       # must cover FastAPI's 40 threads
    assert s.BREVO_API_KEY.get_secret_value() == ""


@pytest.mark.parametrize("missing", ["SECRET_KEY", "DATABASE_URL"])
def test_required_values_have_no_default(env, missing):
    env.delenv(missing)
    with pytest.raises(ValidationError) as e:
        build()
    assert missing in str(e.value)


@pytest.mark.parametrize("bad", ["mysecret", "a" * 31, ""])
def test_short_or_empty_secret_key_is_rejected(env, bad):
    env.setenv("SECRET_KEY", bad)
    with pytest.raises(ValidationError):
        build()


@pytest.mark.parametrize("name,value", [
    ("ACCESS_TOKEN_EXPIRE_MINUTES", "0"), ("ACCESS_TOKEN_EXPIRE_MINUTES", "99999"),
    ("BCRYPT_ROUNDS", "2"), ("BCRYPT_ROUNDS", "40"), ("DB_POOL_SIZE", "0"),
    ("FRAUD_ENABLED", "maybe"), ("ACCESS_TOKEN_EXPIRE_MINUTES", "soon")])
def test_out_of_range_values_are_rejected(env, name, value):
    env.setenv(name, value)
    with pytest.raises(ValidationError):
        build()


# ------------------------------------------------------------------- secrets
def test_secrets_never_appear_in_repr_or_str(env):
    env.setenv("BREVO_API_KEY", "xkeysib-super-secret-api-key")
    s = build()
    text = repr(s) + str(s) + s.model_dump_json()
    for secret in (GOOD_SECRET, "s3cretpw", "xkeysib-super-secret-api-key"):
        assert secret not in text


def test_startup_error_lists_what_is_wrong_but_never_the_value(env, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "tooshort-but-private")
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("ENV_FILE", "no-such-file.env")
    config.get_settings.cache_clear()
    try:
        monkeypatch.setattr(config, "Settings", lambda: Settings(_env_file=None))
        with pytest.raises(RuntimeError) as e:
            config.get_settings()
    finally:
        config.get_settings.cache_clear()
    msg = str(e.value)
    assert "SECRET_KEY" in msg and "DATABASE_URL" in msg
    assert "tooshort-but-private" not in msg
    assert ".env.example" in msg                      # tells you how to fix it


# ----------------------------------------------------------- Brevo key rename
def test_old_smtp_password_name_still_works(env):
    env.setenv("SMTP_PASSWORD", "legacy-key")
    assert build().BREVO_API_KEY.get_secret_value() == "legacy-key"


def test_new_name_wins_when_both_are_set(env):
    env.setenv("SMTP_PASSWORD", "legacy-key")
    env.setenv("BREVO_API_KEY", "new-key")
    assert build().BREVO_API_KEY.get_secret_value() == "new-key"


# ----------------------------------------------------------- derived values
@pytest.mark.parametrize("given,expected", [
    ("postgresql://u:p@h:5/db", "postgresql+psycopg2://u:p@h:5/db"),
    ("postgres://u:p@h:5/db", "postgresql+psycopg2://u:p@h:5/db"),          # Heroku style
    ("postgresql+psycopg2://u:p@h:5/db", "postgresql+psycopg2://u:p@h:5/db"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg2://u:p@h/db?sslmode=require"),
])
def test_database_url_is_normalised_for_sqlalchemy(env, given, expected):
    env.setenv("DATABASE_URL", given)
    assert build().sqlalchemy_url == expected


def test_cors_origins_are_split_and_trimmed(env):
    env.setenv("CORS_ORIGINS", " https://a.com , http://localhost:5500,, ")
    assert build().cors_origins_list == ["https://a.com", "http://localhost:5500"]


# --------------------------------------------------------------- .env handling
def test_values_can_come_from_an_env_file_but_real_env_vars_win(tmp_path, monkeypatch):
    for name in list(Settings.model_fields):
        monkeypatch.delenv(name, raising=False)
    f = tmp_path / "test.env"
    f.write_text(f"SECRET_KEY={'k' * 40}\nDATABASE_URL={GOOD_DB}\nBCRYPT_ROUNDS=5\n"
                 "ALGORIYHM=HS256\n")                       # the old typo'd name is ignored
    assert Settings(_env_file=str(f)).BCRYPT_ROUNDS == 5
    monkeypatch.setenv("BCRYPT_ROUNDS", "7")
    assert Settings(_env_file=str(f)).BCRYPT_ROUNDS == 7    # environment beats the file


def test_unknown_variables_are_ignored(env):
    env.setenv("SOMETHING_RANDOM", "1")
    build()


# ------------------------------------------------ project hygiene (guards)
def test_nothing_outside_config_py_reads_the_environment():
    offenders = []
    for path in list((ROOT / "backend").glob("*.py")) + [ROOT / "main.py"]:
        if path.name == "config.py":
            continue
        code = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines()
                         if not l.strip().startswith("#"))
        if re.search(r"os\.environ|os\.getenv|load_dotenv|from dotenv", code):
            offenders.append(path.name)
    assert offenders == [], f"read config through backend.config.settings instead: {offenders}"


def test_no_hardcoded_secrets_in_source_or_compose():
    needles = ["mysecret", "2468:", ":2468@", "POSTGRES_PASSWORD: 2468", "xkeysib-"]
    files = (list((ROOT / "backend").glob("*.py")) + [ROOT / "main.py", ROOT / "docker-compose.yml"])
    hits = [(f.name, n) for f in files for n in needles
            if n in f.read_text(encoding="utf-8")]
    assert hits == []


def test_env_example_documents_every_setting():
    keys = set(re.findall(r"^([A-Z_]+)=", (ROOT / ".env.example").read_text(), re.M))
    missing = [n for n in Settings.model_fields if n not in keys]
    assert missing == [], f"add these to .env.example: {missing}"


def test_real_env_file_is_git_ignored():
    try:
        r = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT, capture_output=True)
    except FileNotFoundError:
        pytest.skip("git is not installed")
    if r.returncode == 128:
        pytest.skip("not a git repository")
    assert r.returncode == 0, ".env is NOT ignored by git: add a line '.env' to .gitignore"


def test_importing_the_app_without_config_fails_with_a_readable_message():
    import os
    env = {k: v for k, v in os.environ.items()
           if k not in ("SECRET_KEY", "DATABASE_URL")}
    env.update(PYTHONPATH=str(ROOT), ENV_FILE="no-such-file.env")
    r = subprocess.run([sys.executable, "-c", "import main"], env=env, cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "Invalid configuration" in r.stderr
    assert "SECRET_KEY" in r.stderr and "DATABASE_URL" in r.stderr
