"""Weekly Heptr report: the week the Heptr Management Officer has put in for planning

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09 23:30:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'week_reports',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('week_start', sa.Date(), nullable=False),
        sa.Column('remarks', sa.Text(), nullable=False, server_default=''),
        sa.Column('set_by', sa.String(length=100), nullable=False, server_default=''),
        sa.Column('set_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('week_start'),
    )


def downgrade() -> None:
    op.drop_table('week_reports')
