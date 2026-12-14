"""add composite indexes for radar and leaderboard performance

Revision ID: j1k2l3m4n5o6
Revises: i9j0k1l2m3n4
Create Date: 2026-12-14 13:30:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'j1k2l3m4n5o6'
down_revision: Union[str, Sequence[str], None] = 'i9j0k1l2m3n4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXES = [
    ("daily_metrics", "ix_daily_metrics_repo_date", "repo_id, captured_at"),
    ("daily_metrics", "ix_daily_metrics_captured_at", "captured_at"),
    ("computed_metrics", "ix_computed_metrics_repo_id", "repo_id"),
    ("computed_metrics", "ix_computed_metrics_date_vel7", "date, star_velocity_7d"),
    ("computed_metrics", "ix_computed_metrics_date_vel30", "date, star_velocity_30d"),
    ("computed_metrics", "ix_computed_metrics_date_accel", "date, acceleration, star_velocity_7d, trend_score"),
    ("computed_metrics", "ix_computed_metrics_computed_at", "computed_at"),
    ("repositories", "ix_repositories_stars_snapshot", "stars_snapshot"),
    ("repositories", "ix_repositories_active_stars", "is_active, stars_snapshot"),
    ("repositories", "ix_repositories_last_fetched_at", "last_fetched_at"),
    ("category_metrics_daily", "ix_category_metrics_daily_computed_at", "computed_at"),
]


def upgrade() -> None:
    for table_name, index_name, cols_sql in _INDEXES:
        op.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({cols_sql})")


def downgrade() -> None:
    for _, index_name, _ in reversed(_INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {index_name}")
