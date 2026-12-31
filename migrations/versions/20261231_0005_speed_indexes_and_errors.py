"""indexes for lists and search, and the list of unexpected errors

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-31 08:00:00
"""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

# Newest first, one person's rows, or one project's rows, without reading the whole table.
INDEXES = [
    ('ix_enquiries_created_at', 'enquiries', ['created_at']),
    ('ix_enquiries_next_followup_at', 'enquiries', ['next_followup_at']),
    ('ix_site_visits_scheduled_at', 'site_visits', ['scheduled_at']),
    ('ix_projects_created_at', 'projects', ['created_at']),
    ('ix_notifications_user_created', 'notifications', ['user_id', 'created_at']),
    ('ix_media_assets_project_created', 'media_assets', ['project_id', 'created_at']),
    ('ix_snags_assignee_id', 'snags', ['assignee_id']),
    ('ix_service_tickets_assignee_id', 'service_tickets', ['assignee_id']),
    ('ix_attendance_sessions_user_started', 'attendance_sessions', ['user_id', 'started_at']),
    ('ix_attendance_sessions_project_started', 'attendance_sessions', ['project_id', 'started_at']),
    ('ix_expense_bills_created_at', 'expense_bills', ['created_at']),
    ('ix_expense_bills_po_id', 'expense_bills', ['po_id']),
    ('ix_invoices_created_at', 'invoices', ['created_at']),
    ('ix_payments_created_at', 'payments', ['created_at']),
]
# Search for any part of a text (ILIKE '%...%').
SEARCH = [('clients', 'name'), ('clients', 'phone'), ('clients', 'email'), ('enquiries', 'requirements'),
          ('projects', 'title'), ('projects', 'code'), ('audit_events', 'action')]


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)
    op.create_index('ix_notifications_unread', 'notifications', ['user_id'], postgresql_where=sa.text('read_at IS NULL'))
    for table, column in SEARCH:
        op.create_index(f'ix_{table}_{column}_trgm', table, [column], postgresql_using='gin',
                        postgresql_ops={column: 'gin_trgm_ops'})
    op.create_table(
        'error_events',
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('source', sa.String(length=10), nullable=False),
        sa.Column('kind', sa.String(length=120), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('place', sa.String(length=300), nullable=False),
        sa.Column('trace', sa.Text(), nullable=False),
        sa.Column('path', sa.String(length=300), nullable=True),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_reference', sa.String(length=64), nullable=True),
        sa.Column('last_user_id', sa.UUID(), nullable=True),
        sa.Column('release', sa.String(length=64), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['last_user_id'], ['users.id'], name=op.f('fk_error_events_last_user_id_users'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_error_events')),
        sa.UniqueConstraint('fingerprint', name=op.f('uq_error_events_fingerprint')),
    )
    op.create_index('ix_error_events_last_seen_at', 'error_events', ['last_seen_at'])


def downgrade() -> None:
    op.drop_table('error_events')
    for table, column in SEARCH:
        op.drop_index(f'ix_{table}_{column}_trgm', table_name=table)
    op.drop_index('ix_notifications_unread', table_name='notifications')
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
    # pg_trgm stays: it is harmless, and other database objects may use it by then.
