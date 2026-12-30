"""Routes and places not available (weather, snow, landslide...) for a date range

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09 23:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'route_closures',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('place', sa.String(length=50), nullable=False),
        sa.Column('to_place', sa.String(length=50), nullable=False, server_default=''),
        sa.Column('date_from', sa.Date(), nullable=False),
        sa.Column('date_to', sa.Date(), nullable=False),
        sa.Column('reason', sa.String(length=50), nullable=False, server_default=''),
        sa.Column('note', sa.Text(), nullable=False, server_default=''),
        sa.Column('set_by', sa.String(length=100), nullable=False, server_default=''),
        sa.Column('set_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_route_closures_date_from', 'route_closures', ['date_from'])
    op.create_index('ix_route_closures_date_to', 'route_closures', ['date_to'])


def downgrade() -> None:
    op.drop_index('ix_route_closures_date_to', table_name='route_closures')
    op.drop_index('ix_route_closures_date_from', table_name='route_closures')
    op.drop_table('route_closures')
