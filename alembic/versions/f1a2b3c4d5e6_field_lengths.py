"""source.name and source_record.name to 100 chars

Revision ID: f1a2b3c4d5e6
Revises: e7f8a9b0c1d2
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'e7f8a9b0c1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'source', 'name',
        existing_type=sa.String(length=200), type_=sa.String(length=100),
        existing_nullable=False,
        postgresql_using='left(name, 100)',
    )
    op.alter_column(
        'source_record', 'name',
        existing_type=sa.String(length=300), type_=sa.String(length=100),
        existing_nullable=True,
        postgresql_using='left(name, 100)',
    )


def downgrade() -> None:
    op.alter_column(
        'source_record', 'name',
        existing_type=sa.String(length=100), type_=sa.String(length=300),
        existing_nullable=True,
    )
    op.alter_column(
        'source', 'name',
        existing_type=sa.String(length=100), type_=sa.String(length=200),
        existing_nullable=False,
    )
