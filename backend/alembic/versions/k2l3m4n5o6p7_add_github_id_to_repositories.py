"""add nullable unique github_id to repositories

Revision ID: k2l3m4n5o6p7
Revises: j1k2l3m4n5o6
Create Date: 2026-12-29 13:48:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'k2l3m4n5o6p7'
down_revision: Union[str, Sequence[str], None] = 'j1k2l3m4n5o6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('repositories', sa.Column('github_id', sa.BigInteger(), nullable=True))
    op.create_index('ix_repositories_github_id', 'repositories', ['github_id'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_repositories_github_id', table_name='repositories')
    op.drop_column('repositories', 'github_id')
