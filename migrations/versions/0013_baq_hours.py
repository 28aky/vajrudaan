"""The DIV_AQ's split of the season's flying hours among the BAQs

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-10 19:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'baq_hours',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('username', sa.String(length=50), nullable=False),
        sa.Column('hours', sa.Float(), nullable=False),
        sa.Column('set_by', sa.String(length=100), nullable=False, server_default=''),
        sa.Column('set_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('username'),
    )


def downgrade() -> None:
    op.drop_table('baq_hours')
