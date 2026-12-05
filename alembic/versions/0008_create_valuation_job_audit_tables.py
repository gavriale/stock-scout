"""create valuation_job and valuation_job_event tables

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-05 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0008'
down_revision: str | None = '0007'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('valuation_job',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('ticker', sa.String(length=12), nullable=False),
    sa.Column('mode', sa.String(length=10), nullable=False),
    sa.Column('ai', sa.Boolean(), nullable=False),
    sa.Column('reused', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('stage', sa.String(length=16), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cost_usd', sa.Float(), nullable=False),
    sa.Column('budget_usd', sa.Float(), nullable=False),
    sa.Column('searches', sa.Integer(), nullable=False),
    sa.Column('calls', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('error_type', sa.String(length=100), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('traceback', sa.Text(), nullable=True),
    sa.Column('report_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['report_id'], ['valuation_report.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_valuation_job_ticker'), 'valuation_job', ['ticker'], unique=False)
    op.create_index(op.f('ix_valuation_job_status'), 'valuation_job', ['status'], unique=False)
    op.create_table('valuation_job_event',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.String(length=32), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('stage', sa.String(length=16), nullable=True),
    sa.Column('cost_usd', sa.Float(), nullable=False),
    sa.Column('detail', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['job_id'], ['valuation_job.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_valuation_job_event_job_id'), 'valuation_job_event', ['job_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_valuation_job_event_job_id'), table_name='valuation_job_event')
    op.drop_table('valuation_job_event')
    op.drop_index(op.f('ix_valuation_job_status'), table_name='valuation_job')
    op.drop_index(op.f('ix_valuation_job_ticker'), table_name='valuation_job')
    op.drop_table('valuation_job')
