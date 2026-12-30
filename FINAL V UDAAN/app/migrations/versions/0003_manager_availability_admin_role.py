"""helicopter availability, plan availability snapshot, ADMINTIER role renamed ADMIN

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 11:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('availability',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('aircraft', sa.String(length=20), nullable=False),
    sa.Column('hours', sa.Float(), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('set_by', sa.String(length=100), nullable=False),
    sa.Column('set_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('day', 'aircraft')
    )
    with op.batch_alter_table('availability', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_availability_day'), ['day'], unique=False)
    with op.batch_alter_table('plan_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('availability', sa.JSON(), nullable=False,
                                      server_default=sa.text("'{}'")))
    op.execute("UPDATE users SET role = 'ADMIN' WHERE role = 'ADMINTIER'")


def downgrade() -> None:
    op.execute("UPDATE users SET role = 'ADMINTIER' WHERE role = 'ADMIN'")
    with op.batch_alter_table('plan_runs', schema=None) as batch_op:
        batch_op.drop_column('availability')
    with op.batch_alter_table('availability', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_availability_day'))
    op.drop_table('availability')
