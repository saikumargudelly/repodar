import uuid
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

from sqlalchemy import String, Integer, DateTime, ForeignKey, Index
from sqlalchemy.orm import relationship, Mapped, mapped_column

from app.database import Base

if TYPE_CHECKING:
    from app.models.repository import Repository


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DailyMetric(Base):
    __tablename__ = "daily_metrics"

    __table_args__ = (
        Index('ix_daily_metrics_repo_date', 'repo_id', 'captured_at'),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    repo_id: Mapped[str] = mapped_column(String(36), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False, index=True)

    # Raw GitHub metrics
    stars: Mapped[int] = mapped_column(Integer, default=0)
    forks: Mapped[int] = mapped_column(Integer, default=0)
    watchers: Mapped[int] = mapped_column(Integer, default=0)
    contributors: Mapped[int] = mapped_column(Integer, default=0)
    open_issues: Mapped[int] = mapped_column(Integer, default=0)
    closed_issues: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # cumulative closed issues; NULL = not collected
    open_prs: Mapped[int] = mapped_column(Integer, default=0)        # open pull requests
    merged_prs: Mapped[int] = mapped_column(Integer, default=0)      # cumulative merged PRs
    releases: Mapped[int] = mapped_column(Integer, default=0)

    # Commit activity
    commit_count: Mapped[int] = mapped_column(Integer, default=0)      # total commits on default branch
    daily_commit_delta: Mapped[int] = mapped_column(Integer, default=0)  # new commits since last snapshot

    # Intra-day deltas (computed at ingestion time)
    daily_star_delta: Mapped[int] = mapped_column(Integer, default=0)
    daily_fork_delta: Mapped[int] = mapped_column(Integer, default=0)
    daily_pr_delta: Mapped[int] = mapped_column(Integer, default=0)   # new merged PRs since last snapshot

    # Language snapshot
    from sqlalchemy import JSON
    from sqlalchemy.dialects.postgresql import JSONB
    language_breakdown: Mapped[Optional[dict[str, int]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=True)

    repository: Mapped["Repository"] = relationship("Repository", back_populates="daily_metrics")

    def __repr__(self):
        return f"<DailyMetric repo={self.repo_id} stars={self.stars} at={self.captured_at}>"
