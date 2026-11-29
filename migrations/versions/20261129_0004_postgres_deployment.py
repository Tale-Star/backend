"""Store the full API seed range and close PostgreSQL tables to Data API roles."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261129_0004"
down_revision: str | Sequence[str] | None = "20260930_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_TABLES = (
    "creative_scenarios",
    "creative_stories",
    "creative_story_pages",
    "generation_jobs",
)
_PRIVATE_TABLES = (
    *_SEED_TABLES,
    "alembic_version",
    "content_library_items",
    "creative_characters",
    "creative_story_page_characters",
    "creative_style_profiles",
    "identity_users",
)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    for table in _SEED_TABLES:
        op.alter_column(table, "seed", type_=sa.BigInteger())
    for table in _PRIVATE_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

    tables = ", ".join(_PRIVATE_TABLES)
    op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {tables} FROM PUBLIC")
    # Stock PostgreSQL may not have Supabase's roles. The backend connects as the table owner.
    op.execute(
        f"""
        DO $$
        DECLARE api_role text;
        BEGIN
            FOR api_role IN
                SELECT rolname FROM pg_roles
                WHERE rolname IN ('anon', 'authenticated', 'service_role')
            LOOP
                EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE {tables} FROM %I', api_role);
            END LOOP;
        END;
        $$
        """
    )


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        # Keep the tables private even when an older backend is restored.
        for table in _SEED_TABLES:
            op.alter_column(table, "seed", type_=sa.Integer())
