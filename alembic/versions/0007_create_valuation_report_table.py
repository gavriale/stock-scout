"""create valuation_report table

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('valuation_report',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('ticker', sa.String(length=12), nullable=False),
    sa.Column('as_of', sa.Date(), nullable=False),
    sa.Column('ai', sa.Boolean(), nullable=False),
    sa.Column('customized', sa.Boolean(), nullable=False),
    sa.Column('report', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_valuation_report_ticker'), 'valuation_report', ['ticker'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_valuation_report_ticker'), table_name='valuation_report')
    op.drop_table('valuation_report')
