"""drop the theme screener tables and company.is_active

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05 18:00:00.000000

The product is the valuation, the brief and Ask. The theme screener (themes, tags, fundamentals
snapshots, screen results, the is_active flag) is removed. DESTRUCTIVE: the rows in these tables
are deleted. The downgrade recreates the empty tables, not the data.
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table('screen_result')
    op.drop_table('fundamentals_snapshot')
    op.drop_table('company_theme_tag')
    op.drop_index(op.f('ix_theme_slug'), table_name='theme')
    op.drop_table('theme')
    op.drop_column('company', 'is_active')


def downgrade() -> None:
    op.add_column('company', sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table('theme',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=50), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_theme_slug'), 'theme', ['slug'], unique=True)
    op.create_table('company_theme_tag',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('theme_id', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('matched_keywords', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], ),
    sa.ForeignKeyConstraint(['theme_id'], ['theme.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'theme_id')
    )
    op.create_table('fundamentals_snapshot',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('as_of_date', sa.Date(), nullable=False),
    sa.Column('pe_ratio', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('eps', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('revenue_growth_yoy', sa.Numeric(precision=6, scale=4), nullable=True),
    sa.Column('gross_margin', sa.Numeric(precision=6, scale=4), nullable=True),
    sa.Column('debt_to_equity', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('cash', sa.Numeric(precision=16, scale=2), nullable=True),
    sa.Column('cash_burn_quarterly', sa.Numeric(precision=16, scale=2), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('screen_result',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('theme_id', sa.Integer(), nullable=False),
    sa.Column('score', sa.Float(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reasons', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('scoring_config_version', sa.String(length=20), nullable=False),
    sa.Column('computed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], ),
    sa.ForeignKeyConstraint(['theme_id'], ['theme.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
