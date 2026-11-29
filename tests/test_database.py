"""Pruebas de configuración de la base de datos."""

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import text

from app.shared.config.settings import Settings
from app.shared.database.session import (
    create_database_engine,
    create_session_factory,
    get_database_url,
)


def test_supabase_session_pooler_url_uses_psycopg_and_verified_tls() -> None:
    settings = Settings(
        _env_file=None,
        database_url=(
            "postgresql://postgres.project:sample%40value"
            "@aws-0-region.pooler.supabase.com:5432/postgres"
        ),
    )
    url = get_database_url(settings)
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "sample@value"
    assert url.query == {"sslmode": "verify-full", "sslrootcert": "system"}
    assert "sample%40value" not in repr(settings)


@pytest.mark.parametrize(
    ("port", "query", "message"),
    [
        (6543, "", "pooler de sesión"),
        (5432, "?sslmode=require", "sslmode=verify-full"),
    ],
)
def test_supabase_pooler_rejects_unsafe_config(port: int, query: str, message: str) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"postgresql://aws-0-region.pooler.supabase.com:{port}/postgres{query}",
    )
    with pytest.raises(ValueError, match=message):
        get_database_url(settings)


def test_production_rejects_short_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(_env_file=None, app_env="production", jwt_secret_key=SecretStr("sample"))


def test_sqlite_uses_write_ahead_logging(test_settings: Settings) -> None:
    engine = create_database_engine(test_settings)
    try:
        with engine.connect() as connection:
            journal_mode = connection.execute(text("PRAGMA journal_mode")).scalar_one()
        assert journal_mode == "wal"
    finally:
        engine.dispose()


def test_session_factory_creates_sessions(test_settings: Settings) -> None:
    engine = create_database_engine(test_settings)
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            assert session.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()
