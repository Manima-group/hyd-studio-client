"""the discount a client asks for on a quotation

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22 14:30:00
"""
import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('quotation_responses', sa.Column('requested_discount_percent', sa.Numeric(7, 4), nullable=True))
    op.create_check_constraint(
        op.f('ck_quotation_responses_requested_discount'), 'quotation_responses',
        'requested_discount_percent IS NULL OR (requested_discount_percent > 0 AND requested_discount_percent < 100)')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_quotation_responses_requested_discount'), 'quotation_responses', type_='check')
    op.drop_column('quotation_responses', 'requested_discount_percent')
