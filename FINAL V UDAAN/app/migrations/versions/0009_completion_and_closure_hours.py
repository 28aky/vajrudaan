"""Sortie completion by the Heptr Management Officer; part-day and permanent route closures

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN: a batch rebuild would trip the foreign keys on these tables.
    op.add_column('sorties', sa.Column('completion', sa.String(length=20), nullable=False,
                                       server_default=''))
    op.add_column('sorties', sa.Column('completion_note', sa.Text(), nullable=False,
                                       server_default=''))
    op.add_column('sorties', sa.Column('completed_by', sa.String(length=100), nullable=False,
                                       server_default=''))
    op.add_column('sorties', sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('sorties', sa.Column('flown_passengers', sa.Integer(), nullable=True))
    op.add_column('sorties', sa.Column('flown_cargo_kg', sa.Float(), nullable=True))
    op.add_column('route_closures', sa.Column('start_min', sa.Integer(), nullable=True))
    op.add_column('route_closures', sa.Column('end_min', sa.Integer(), nullable=True))
    op.add_column('route_closures', sa.Column('permanent', sa.Boolean(), nullable=False,
                                              server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('route_closures', schema=None) as batch_op:
        batch_op.drop_column('permanent')
        batch_op.drop_column('end_min')
        batch_op.drop_column('start_min')
    with op.batch_alter_table('sorties', schema=None) as batch_op:
        for col in ('flown_cargo_kg', 'flown_passengers', 'completed_at', 'completed_by',
                    'completion_note', 'completion'):
            batch_op.drop_column(col)
