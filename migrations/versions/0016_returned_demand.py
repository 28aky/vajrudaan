"""Demand returned by a sortie reported not completed: the new demand list remembers the
sortie it came from

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-18 21:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('demand_lists') as batch:
        batch.add_column(sa.Column('returned_from_sortie', sa.Integer(), nullable=True))
        batch.create_index('ix_demand_lists_returned_from_sortie', ['returned_from_sortie'])


def downgrade() -> None:
    with op.batch_alter_table('demand_lists') as batch:
        batch.drop_index('ix_demand_lists_returned_from_sortie')
        batch.drop_column('returned_from_sortie')
