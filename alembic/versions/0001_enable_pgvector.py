"""enable pgvector extension

Revision ID: 0001
Revises:
Create Date: 2026-10-13

Infra-only migration: turns on the `vector` extension that pgvector columns
(added in Slice 3, for 10-K chunk embeddings) will depend on. The
pgvector/pgvector Docker image ships the extension's files, but each
database still has to CREATE EXTENSION it explicitly.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS vector")
