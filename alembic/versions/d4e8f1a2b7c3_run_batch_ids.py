"""batch_ids for reconciliation_run (merge heads)

Revision ID: d4e8f1a2b7c3
Revises: a619846b759e, f1a2b3c4d5e6
Create Date: 2026-12-16 22:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd4e8f1a2b7c3'
down_revision: Union[str, Sequence[str], None] = ('a619846b759e', 'f1a2b3c4d5e6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('reconciliation_run',
                  sa.Column('batch_ids', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reconciliation_run', 'batch_ids')
