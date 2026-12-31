"""invoices that follow the quotation, credit notes, and saved terms

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-31 09:00:00
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column('quotation_versions', sa.Column('default_tax_rate_id', sa.UUID(), nullable=True))
    op.create_foreign_key(op.f('fk_quotation_versions_default_tax_rate_id_tax_rates'), 'quotation_versions', 'tax_rates',
                          ['default_tax_rate_id'], ['id'], ondelete='RESTRICT')
    op.add_column('quotation_versions', sa.Column('intro', sa.Text(), nullable=True))
    op.add_column('quotation_versions', sa.Column('terms_list', JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.add_column('invoices', sa.Column('terms_list', JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.add_column('invoices', sa.Column('auto', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('invoices', sa.Column('part', sa.Integer(), server_default='0', nullable=False))
    op.add_column('invoices', sa.Column('fixed_amount', sa.Numeric(14, 2), nullable=True))
    op.add_column('invoices', sa.Column('own_fields', JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.add_column('invoices', sa.Column('credited', sa.Numeric(14, 2), server_default='0', nullable=False))
    op.drop_constraint(op.f('ck_invoices_paid'), 'invoices', type_='check')
    op.create_check_constraint(op.f('ck_invoices_paid'), 'invoices', 'paid >= 0 AND credited >= 0 AND paid + credited <= total')
    op.create_table(
        'credit_notes',
        sa.Column('project_id', sa.UUID(), nullable=False),
        sa.Column('invoice_id', sa.UUID(), nullable=False),
        sa.Column('number', sa.String(length=40), nullable=True),
        sa.Column('status', sa.String(length=40), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('note_date', sa.Date(), nullable=True),
        sa.Column('net', sa.Numeric(14, 2), nullable=False),
        sa.Column('tax', sa.Numeric(14, 2), nullable=False),
        sa.Column('total', sa.Numeric(14, 2), nullable=False),
        sa.Column('lines', JSONB, nullable=False),
        sa.Column('document_media_id', sa.UUID(), nullable=True),
        sa.Column('document_sha256', sa.String(length=64), nullable=True),
        sa.Column('issued_by', sa.UUID(), nullable=True),
        sa.Column('issued_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.CheckConstraint('total > 0 AND total = net + tax', name=op.f('ck_credit_notes_amounts')),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_credit_notes_project_id_projects'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], name=op.f('fk_credit_notes_invoice_id_invoices'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['document_media_id'], ['media_assets.id'], name=op.f('fk_credit_notes_document_media_id_media_assets'),
                                ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['issued_by'], ['users.id'], name=op.f('fk_credit_notes_issued_by_users'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_credit_notes')),
        sa.UniqueConstraint('number', name=op.f('uq_credit_notes_number')),
    )
    for column in ('project_id', 'invoice_id', 'status'):
        op.create_index(op.f(f'ix_credit_notes_{column}'), 'credit_notes', [column])


    op.create_table(
        'terms_items',
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('locale', sa.String(length=5), nullable=False),
        sa.Column('sort', sa.Integer(), nullable=False),
        sa.Column('on_quotation', sa.Boolean(), nullable=False),
        sa.Column('on_invoice', sa.Boolean(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_terms_items')),
    )


def downgrade() -> None:
    op.drop_table('terms_items')
    op.drop_table('credit_notes')
    op.drop_constraint(op.f('ck_invoices_paid'), 'invoices', type_='check')
    op.create_check_constraint(op.f('ck_invoices_paid'), 'invoices', 'paid >= 0 AND paid <= total')
    for column in ('terms_list', 'credited', 'own_fields', 'fixed_amount', 'part', 'auto'):
        op.drop_column('invoices', column)
    op.drop_constraint(op.f('fk_quotation_versions_default_tax_rate_id_tax_rates'), 'quotation_versions', type_='foreignkey')
    for column in ('terms_list', 'intro', 'default_tax_rate_id'):
        op.drop_column('quotation_versions', column)
