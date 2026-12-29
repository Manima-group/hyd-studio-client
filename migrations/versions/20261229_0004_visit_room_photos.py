"""photos that belong to one measured room of a site visit, and the unit the room was measured in

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-29 09:00:00
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('site_visit_measurements', sa.Column('unit', sa.String(length=5), server_default='ft', nullable=False))
    op.add_column('media_assets', sa.Column('visit_room_id', sa.UUID(), nullable=True))
    op.create_index(op.f('ix_media_assets_visit_room_id'), 'media_assets', ['visit_room_id'])
    op.create_foreign_key(op.f('fk_media_assets_visit_room_id_site_visit_measurements'), 'media_assets',
                          'site_visit_measurements', ['visit_room_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_media_assets_visit_room_id_site_visit_measurements'), 'media_assets', type_='foreignkey')
    op.drop_index(op.f('ix_media_assets_visit_room_id'), table_name='media_assets')
    op.drop_column('media_assets', 'visit_room_id')
    op.drop_column('site_visit_measurements', 'unit')
