"""sorties with several stops, halting time per helicopter and day

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09 14:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('sorties', schema=None) as batch_op:
        batch_op.alter_column('helipad', existing_type=sa.String(length=50),
                              type_=sa.String(length=200), existing_nullable=False)
        batch_op.add_column(sa.Column('halt_min', sa.Integer(), nullable=False,
                                      server_default='0'))
        batch_op.add_column(sa.Column('stops', sa.JSON(), nullable=False,
                                      server_default=sa.text("'[]'")))
    with op.batch_alter_table('availability', schema=None) as batch_op:
        batch_op.add_column(sa.Column('halt_min', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('availability', schema=None) as batch_op:
        batch_op.drop_column('halt_min')
    with op.batch_alter_table('sorties', schema=None) as batch_op:
        batch_op.drop_column('stops')
        batch_op.drop_column('halt_min')
        batch_op.alter_column('helipad', existing_type=sa.String(length=200),
                              type_=sa.String(length=50), existing_nullable=False)
