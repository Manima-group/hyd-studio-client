"""site locations, and enquiry site visits: priority, client decision, approval, on-site measurements and photos

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22 07:20:00
"""
import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('enquiries', sa.Column('site_address', sa.Text(), nullable=True))
    for table in ('enquiries', 'projects'):
        op.add_column(table, sa.Column('site_latitude', sa.Float(), nullable=True))
        op.add_column(table, sa.Column('site_longitude', sa.Float(), nullable=True))
        op.add_column(table, sa.Column('site_map_url', sa.Text(), nullable=True))
    op.add_column('site_visits', sa.Column('priority', sa.String(length=10), server_default='normal', nullable=False))
    op.add_column('site_visits', sa.Column('address', sa.Text(), nullable=True))
    op.add_column('site_visits', sa.Column('started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('site_visits', sa.Column('client_decision', sa.String(length=10), nullable=True))
    op.add_column('site_visits', sa.Column('client_decision_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('site_visits', sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True))
    for col in ('start_latitude', 'start_longitude', 'start_accuracy_m'):
        op.add_column('site_visits', sa.Column(col, sa.Float(), nullable=True))
    op.add_column('site_visits', sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('site_visits', sa.Column('reviewed_by', sa.UUID(), nullable=True))
    op.add_column('site_visits', sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('site_visits', sa.Column('review_note', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_site_visits_reviewed_by_users'), 'site_visits', 'users', ['reviewed_by'], ['id'],
                          ondelete='RESTRICT')
    op.add_column('site_visits', sa.Column('created_by', sa.UUID(), nullable=True))
    op.create_foreign_key(op.f('fk_site_visits_created_by_users'), 'site_visits', 'users', ['created_by'], ['id'],
                          ondelete='RESTRICT')
    op.execute("UPDATE site_visits SET closed_at = updated_at WHERE status IN ('completed', 'cancelled')")
    op.create_table(
        'site_visit_measurements',
        sa.Column('visit_id', sa.UUID(), nullable=False),
        sa.Column('room_name', sa.String(length=120), nullable=False),
        sa.Column('room_type', sa.String(length=30), nullable=False),
        sa.Column('length_ft', sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column('length_in', sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column('width_ft', sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column('width_in', sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column('height_ft', sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column('height_in', sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column('area_sqft', sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_by', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_site_visit_measurements_created_by_users'),
                                ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['visit_id'], ['site_visits.id'],
                                name=op.f('fk_site_visit_measurements_visit_id_site_visits'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_site_visit_measurements')),
    )
    op.create_index(op.f('ix_site_visit_measurements_visit_id'), 'site_visit_measurements', ['visit_id'])
    op.add_column('media_assets', sa.Column('site_visit_id', sa.UUID(), nullable=True))
    op.create_foreign_key(op.f('fk_media_assets_site_visit_id_site_visits'), 'media_assets', 'site_visits',
                          ['site_visit_id'], ['id'], ondelete='RESTRICT')
    op.create_index(op.f('ix_media_assets_site_visit_id'), 'media_assets', ['site_visit_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_media_assets_site_visit_id'), table_name='media_assets')
    op.drop_constraint(op.f('fk_media_assets_site_visit_id_site_visits'), 'media_assets', type_='foreignkey')
    op.drop_column('media_assets', 'site_visit_id')
    op.drop_table('site_visit_measurements')
    op.drop_constraint(op.f('fk_site_visits_created_by_users'), 'site_visits', type_='foreignkey')
    op.drop_constraint(op.f('fk_site_visits_reviewed_by_users'), 'site_visits', type_='foreignkey')
    for col in ('created_by', 'review_note', 'reviewed_at', 'reviewed_by', 'submitted_at', 'start_accuracy_m',
                'start_longitude', 'start_latitude', 'closed_at', 'client_decision_at', 'client_decision', 'started_at',
                'address', 'priority'):
        op.drop_column('site_visits', col)
    for table in ('enquiries', 'projects'):
        for col in ('site_map_url', 'site_longitude', 'site_latitude'):
            op.drop_column(table, col)
    op.drop_column('enquiries', 'site_address')
