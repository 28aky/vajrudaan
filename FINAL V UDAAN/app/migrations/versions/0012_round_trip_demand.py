"""Round-trip demand: a halt at the far end, then back the same day

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-10 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN: a batch rebuild would trip the foreign keys on these tables.
    op.add_column('demand_lines', sa.Column('round_halt_min', sa.Integer(), nullable=True))
    op.add_column('unmet_demand', sa.Column('trip', sa.String(length=10), nullable=False,
                                            server_default=''))
    op.add_column('unmet_demand', sa.Column('halt_min', sa.Integer(), nullable=False,
                                            server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('unmet_demand', schema=None) as batch_op:
        batch_op.drop_column('halt_min')
        batch_op.drop_column('trip')
    with op.batch_alter_table('demand_lines', schema=None) as batch_op:
        batch_op.drop_column('round_halt_min')
