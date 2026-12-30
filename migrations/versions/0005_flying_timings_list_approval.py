"""flying timings per helicopter and day; DIV_AQ approval of demand lists

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('availability', schema=None) as batch_op:
        batch_op.add_column(sa.Column('start_min', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('end_min', sa.Integer(), nullable=True))
    with op.batch_alter_table('demand_lists', schema=None) as batch_op:
        batch_op.add_column(sa.Column('approved_by', sa.String(length=50), nullable=False,
                                      server_default=''))
        batch_op.add_column(sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('demand_lists', schema=None) as batch_op:
        batch_op.drop_column('approved_at')
        batch_op.drop_column('approved_by')
    with op.batch_alter_table('availability', schema=None) as batch_op:
        batch_op.drop_column('end_min')
        batch_op.drop_column('start_min')
