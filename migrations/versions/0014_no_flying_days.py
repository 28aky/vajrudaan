"""No-flying days set by the Heptr Management Officer (whole fleet or one helicopter)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'no_flying_days',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('aircraft', sa.String(length=20), nullable=False, server_default=''),
        sa.Column('reason', sa.Text(), nullable=False, server_default=''),
        sa.Column('set_by', sa.String(length=100), nullable=False, server_default=''),
        sa.Column('set_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('day', 'aircraft'),
    )
    op.create_index('ix_no_flying_days_day', 'no_flying_days', ['day'])


def downgrade() -> None:
    op.drop_index('ix_no_flying_days_day', table_name='no_flying_days')
    op.drop_table('no_flying_days')
