"""Helicopter endurance: refuelling on sorties

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-10 16:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN: a batch rebuild would trip the foreign keys on this table.
    op.add_column('sorties', sa.Column('refuel_min', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('sorties', sa.Column('refuel_at', sa.String(length=50), nullable=True))
    op.add_column('sorties', sa.Column('home_refuel_min', sa.Integer(), nullable=False,
                                       server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('sorties', schema=None) as batch_op:
        batch_op.drop_column('home_refuel_min')
        batch_op.drop_column('refuel_at')
        batch_op.drop_column('refuel_min')
