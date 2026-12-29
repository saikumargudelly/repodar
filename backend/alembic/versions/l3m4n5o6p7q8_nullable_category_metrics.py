"""make category_metrics_daily weekly_velocity and mom_growth_pct nullable

Revision ID: l3m4n5o6p7q8
Revises: k2l3m4n5o6p7
Create Date: 2026-12-29 21:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'l3m4n5o6p7q8'
down_revision: Union[str, Sequence[str], None] = 'k2l3m4n5o6p7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'category_metrics_daily',
        'weekly_velocity',
        existing_type=sa.Float(),
        nullable=True,
        server_default=None,
    )
    op.alter_column(
        'category_metrics_daily',
        'mom_growth_pct',
        existing_type=sa.Float(),
        nullable=True,
        server_default=None,
    )


def downgrade() -> None:
    op.execute("UPDATE category_metrics_daily SET weekly_velocity = 0.0 WHERE weekly_velocity IS NULL")
    op.execute("UPDATE category_metrics_daily SET mom_growth_pct = 0.0 WHERE mom_growth_pct IS NULL")
    op.alter_column(
        'category_metrics_daily',
        'weekly_velocity',
        existing_type=sa.Float(),
        nullable=False,
        server_default='0',
    )
    op.alter_column(
        'category_metrics_daily',
        'mom_growth_pct',
        existing_type=sa.Float(),
        nullable=False,
        server_default='0',
    )
