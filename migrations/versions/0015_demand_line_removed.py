"""The DIV_AQ removes single demand lines: who removed a line and when (kept on record,
left out of plans)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-18 16:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('demand_lines') as batch:
        batch.add_column(sa.Column('removed_by', sa.String(length=50), nullable=True))
        batch.add_column(sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('demand_lines') as batch:
        batch.drop_column('removed_at')
        batch.drop_column('removed_by')
