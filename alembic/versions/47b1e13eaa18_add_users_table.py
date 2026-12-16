from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '47b1e13eaa18'
down_revision: Union[str, Sequence[str], None] = '73a553ff71a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
