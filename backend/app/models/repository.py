import uuid
from datetime import datetime, timezone
from typing import Optional, List, TYPE_CHECKING

from sqlalchemy import BigInteger, String, Integer, DateTime, Text, Boolean, Index
from sqlalchemy.orm import relationship, Mapped, mapped_column

from app.database import Base

if TYPE_CHECKING:
    from app.models.computed_metrics import ComputedMetric
    from app.models.daily_metrics import DailyMetric


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Repository(Base):
    __tablename__ = "repositories"

    __table_args__ = (
        Index('ix_repositories_owner_name', 'owner', 'name', unique=False),
        Index('ix_repositories_source_active', 'source', 'is_active'),
        Index('ix_repositories_categories_gin', 'categories', postgresql_using='gin'),
        Index('ix_repositories_active_stars', 'is_active', 'stars_snapshot'),
        Index('ix_repositories_last_fetched_at', 'last_fetched_at'),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()), index=True)
    github_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True, unique=True, index=True, default=None)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    github_url: Mapped[str] = mapped_column(String(512), nullable=False)
    primary_language: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    github_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, default=None)
    age_days: Mapped[int] = mapped_column(Integer, default=0)

    # Incremental-fetch cursor — updated after each successful ingestion.
    # Subsequent runs only pull GitHub data *since* this timestamp,
    # reducing API calls by ~80-90 % after the first full snapshot.
    last_fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, default=None)

    # ── Auto-discovery tracking ───────────────────────────────────────────────
    # is_active  : False repos are skipped during daily ingestion (but kept in
    #              DB for historical data). Gets flipped back to True if a repo
    #              resurfaces in GitHub Trending / Search.
    # source     : "seed" repos (from repos.yaml) are NEVER auto-deactivated.
    #              "auto_discovered" repos are deactivated after STALE_DAYS
    #              (default 60) of not appearing in any trending/search result.
    # discovered_at      : timestamp when first auto-added to the DB.
    # last_seen_trending : updated every day the repo appears in any
    #                      trending/search result — drives deactivation logic.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="seed")
    discovered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, default=None)
    last_seen_trending: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, default=None)

    from sqlalchemy import JSON
    from sqlalchemy.dialects.postgresql import JSONB
    topics: Mapped[Optional[list[str]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=True, default=None)
    tech_stack_json: Mapped[Optional[list[str]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=True, default=None)
    dependencies_json: Mapped[Optional[dict]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=True, default=None)
    categories: Mapped[Optional[list[str]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=True, default=None)
    ecosystem_data_json: Mapped[Optional[dict]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=True, default=None)
    license_category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, default="unknown")
    has_ci_cd: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_tests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Current total stars snapshot — denormalised here for fast Early-Radar
    # queries without joining daily_metrics. Updated by the ingestion pipeline.
    stars_snapshot: Mapped[int] = mapped_column(Integer, default=0, index=True)

    # AI-generated plain-English summary (3 sentences, refreshed weekly)
    repo_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    repo_summary_generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, default=None)

    # Commit activity heatmap — JSON array of {date, count} for 52 weeks
    commit_activity_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    commit_activity_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, default=None)

    # Relationships
    daily_metrics: Mapped[List["DailyMetric"]] = relationship("DailyMetric", back_populates="repository", cascade="all, delete-orphan")
    computed_metrics: Mapped[List["ComputedMetric"]] = relationship("ComputedMetric", back_populates="repository", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Repository {self.owner}/{self.name} [{self.category}]>"
