"""From -> To demand: pick-up place on demand lines and unmet demand; landing base and route
of From -> To sorties

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09 22:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN: a batch rebuild would trip the foreign keys on these tables.
    op.add_column('demand_lines', sa.Column('from_place', sa.String(length=50), nullable=False,
                                            server_default=''))
    op.add_column('unmet_demand', sa.Column('origin', sa.String(length=50), nullable=False,
                                            server_default=''))
    op.add_column('sorties', sa.Column('end_base', sa.String(length=50), nullable=True))
    op.add_column('sorties', sa.Column('route', sa.JSON(), nullable=False,
                                       server_default=sa.text("'[]'")))


def downgrade() -> None:
    with op.batch_alter_table('sorties', schema=None) as batch_op:
        batch_op.drop_column('route')
        batch_op.drop_column('end_base')
    with op.batch_alter_table('unmet_demand', schema=None) as batch_op:
        batch_op.drop_column('origin')
    with op.batch_alter_table('demand_lines', schema=None) as batch_op:
        batch_op.drop_column('from_place')
