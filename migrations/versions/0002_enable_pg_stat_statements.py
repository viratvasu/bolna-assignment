"""enable pg_stat_statements

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 23:12:23.186278

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Per-query timings for load tests. Needs shared_preload_libraries (docker-compose.yml).
    # Hand-written: autogenerate only compares tables, not extensions.
    # Optional: on a managed Postgres without permission, log a notice instead of
    # failing, so the migration (and the API that waits for it) still goes ahead.
    op.execute("""
        DO $$
        BEGIN
            CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
        EXCEPTION WHEN insufficient_privilege OR undefined_file THEN
            RAISE NOTICE 'pg_stat_statements not enabled: %', SQLERRM;
        END $$
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP EXTENSION IF EXISTS pg_stat_statements")
