"""performance indexes for reconciliation queries

Revision ID: c4d5e6f7a8b9
Revises: 9dfce93b004c
Create Date: 2026-12-10 12:40:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'c4d5e6f7a8b9'
down_revision: Union[str, Sequence[str], None] = '9dfce93b004c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_asset_reconciliation_run_id', 'asset',
                    ['reconciliation_run_id'])
    op.create_index('ix_issue_reconciliation_run_id', 'issue',
                    ['reconciliation_run_id'])
    op.create_index('ix_issue_batch_id', 'issue', ['batch_id'])
    op.create_index('ix_issue_ref_issue_id', 'issue_ref', ['issue_id'])
    op.create_index('ix_issue_ref_batch_row', 'issue_ref',
                    ['batch_id', 'row_number'])
    op.create_index('ix_source_record_asset_id', 'source_record', ['asset_id'])


def downgrade() -> None:
    op.drop_index('ix_source_record_asset_id', table_name='source_record')
    op.drop_index('ix_issue_ref_batch_row', table_name='issue_ref')
    op.drop_index('ix_issue_ref_issue_id', table_name='issue_ref')
    op.drop_index('ix_issue_batch_id', table_name='issue')
    op.drop_index('ix_issue_reconciliation_run_id', table_name='issue')
    op.drop_index('ix_asset_reconciliation_run_id', table_name='asset')
