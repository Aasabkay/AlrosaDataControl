"""created_by for batch and run

Revision ID: a619846b759e
Revises: e7f8a9b0c1d2
Create Date: 2026-12-16 18:24:08.968376

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a619846b759e'
down_revision: Union[str, Sequence[str], None] = 'e7f8a9b0c1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('import_batch', sa.Column('created_by_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_import_batch_created_by_id', 'import_batch', 'users', ['created_by_id'], ['id'])
    op.add_column('reconciliation_run', sa.Column('created_by_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_reconciliation_run_created_by_id', 'reconciliation_run', 'users', ['created_by_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_reconciliation_run_created_by_id', 'reconciliation_run', type_='foreignkey')
    op.drop_column('reconciliation_run', 'created_by_id')
    op.drop_constraint('fk_import_batch_created_by_id', 'import_batch', type_='foreignkey')
    op.drop_column('import_batch', 'created_by_id')
