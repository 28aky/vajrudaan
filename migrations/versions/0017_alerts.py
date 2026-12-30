"""Alerts for the DIV_AQ: changes by the Heptr Management Officer that touch approved sorties

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-20 21:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'alerts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('by_user', sa.String(100), nullable=False, server_default=''),
        sa.Column('kind', sa.String(30), nullable=False, server_default=''),
        sa.Column('title', sa.Text(), nullable=False, server_default=''),
        sa.Column('lines', sa.JSON(), nullable=False),
        sa.Column('plans', sa.JSON(), nullable=False),
        sa.Column('conflict', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('seen_by', sa.String(100), nullable=False, server_default=''),
        sa.Column('seen_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_alerts_created_at', 'alerts', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_alerts_created_at', table_name='alerts')
    op.drop_table('alerts')
