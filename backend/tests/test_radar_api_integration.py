from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import ComputedMetric, DailyMetric, Repository


def test_radar_early_integration_verticals_and_scores():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    db = TestingSessionLocal()
    now = datetime.now(timezone.utc)
    today = date.today()

    repos_spec = [
        ("ducklelabs", "duckle", "Data Engineering", 420, 45.0, 2.5),
        ("weifuwan", "seatunnel-web", "OSS Tools", 380, 40.0, 2.2),
        ("ZhangJinHaHaHa", "AgentLens", "DevTools", 510, 55.0, 2.8),
        ("acme", "fast-rag", "AI / ML", 610, 62.0, 3.1),
        ("acme", "sql-lite-ui", "Data Engineering", 290, 35.0, 1.9),
        ("acme", "chain-index", "Blockchain", 340, 30.0, 1.7),
    ]

    for idx, (owner, name, cat, stars, vel7, accel) in enumerate(repos_spec, start=1):
        repo_id = f"{owner}/{name}"
        db.add(
            Repository(
                id=repo_id,
                owner=owner,
                name=name,
                category=cat,
                github_url=f"https://github.com/{repo_id}",
                age_days=45,
                last_fetched_at=now,
            )
        )
        db.add(
            ComputedMetric(
                repo_id=repo_id,
                date=today,
                trend_score=0.5 + idx * 0.05,
                acceleration=accel,
                star_velocity_7d=vel7,
                star_velocity_30d=vel7 * 0.7,
                sustainability_score=0.75,
                sustainability_label="GREEN",
                computed_at=now,
            )
        )
        for d_off in range(7):
            d_dt = now - timedelta(days=6 - d_off)
            db.add(
                DailyMetric(
                    repo_id=repo_id,
                    captured_at=d_dt,
                    stars=stars + d_off * 20,
                    daily_star_delta=20 + d_off * 4,
                )
            )
    db.commit()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        resp = client.get("/dashboard/radar?stage=early")
        assert resp.status_code == 200
        rows = resp.json()
        by_id = {r["repo_id"]: r for r in rows}

        assert by_id["ducklelabs/duckle"]["category"] == "Data & Infra"
        assert by_id["weifuwan/seatunnel-web"]["category"] == "Data & Infra"
        assert by_id["ZhangJinHaHaHa/AgentLens"]["category"] == "AI / ML"

        categories = {r["category"] for r in rows}
        assert "Data Engineering" not in categories
        assert "Blockchain" not in categories

        top5_scores = [r["breakout_score_normalized"] for r in rows[:5]]
        assert len(top5_scores) == 5
        assert len(set(top5_scores)) == 5
        assert all(isinstance(s, int) and 0 <= s <= 100 for s in top5_scores)
    finally:
        app.dependency_overrides.clear()
        db.close()
