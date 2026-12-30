"""the demand lines each plan was made from (to send each sortie to its BAQs)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09 20:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A plain ADD COLUMN: a batch rebuild of plan_runs trips the sorties' foreign keys.
    op.add_column('plan_runs', sa.Column('demand_lines', sa.JSON(), nullable=False,
                                         server_default=sa.text("'[]'")))


def downgrade() -> None:
    with op.batch_alter_table('plan_runs', schema=None) as batch_op:
        batch_op.drop_column('demand_lines')
