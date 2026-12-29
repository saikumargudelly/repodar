"""
Tests for dynamic organization intelligence and delta addition/pruning.
Verifies purely dynamic database-driven organization discovery without static hardcoding.
"""
import pytest
from app.database import Base, SessionLocal, engine
from app.models.repository import Repository
from app.models.dynamic_organization import DynamicOrganization
from app.services.organization_intelligence import (
    sync_dynamic_organizations,
    prune_dynamic_organizations,
    get_rotational_organizations,
)


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # Clear test dynamic orgs
        db.query(DynamicOrganization).delete()
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        db.query(DynamicOrganization).delete()
        db.commit()
    finally:
        db.close()


def test_dynamic_organization_delta_addition_from_repo_signals():
    """Verify that organizations are dynamically extracted and added from repository signals without hardcoding."""
    db = SessionLocal()
    try:
        # Create test repository with technology topics and high stars
        test_repo = Repository(
            id="test-vllm-repo",
            owner="vllm-project",
            name="vllm",
            category="Inference Engines",
            topics=["vllm", "inference", "llm-serving", "paged-attention"],
            stars_snapshot=45000,
            github_url="https://github.com/vllm-project/vllm",
            is_active=True,
            source="auto_discovered",
        )
        db.add(test_repo)
        db.commit()

        # Run dynamic intelligence synchronization
        res = sync_dynamic_organizations(db)
        assert res["added"] >= 1

        # Check database
        org = db.query(DynamicOrganization).filter_by(login="vllm-project").first()
        assert org is not None
        assert org.delta_status == "active"
        assert org.is_active is True
        assert org.total_stars >= 45000
        assert "vllm" in org.technologies
        assert org.primary_technology == "Inference Engines"

    finally:
        # Cleanup
        db.query(Repository).filter_by(id="test-vllm-repo").delete()
        db.commit()
        db.close()


def test_dynamic_organization_delta_pruning():
    """Verify that organizations with no active repositories transition to stale state (delta pruning)."""
    db = SessionLocal()
    try:
        # Create a test organization with an inactive repo
        test_repo = Repository(
            id="test-stale-repo",
            owner="abandoned-ai-lab",
            name="old-tool",
            category="AI / ML",
            topics=["ai"],
            stars_snapshot=200,
            github_url="https://github.com/abandoned-ai-lab/old-tool",
            is_active=False,  # Inactive!
            source="auto_discovered",
        )
        test_org = DynamicOrganization(
            id="org-abandoned",
            login="abandoned-ai-lab",
            primary_technology="AI / ML",
            technologies=["ai"],
            repo_count=1,
            total_stars=200,
            is_active=True,
            delta_status="active",
        )
        db.add(test_repo)
        db.add(test_org)
        db.commit()

        # Run pruning
        res = prune_dynamic_organizations(db)
        assert res["pruned"] >= 1

        # Verify state transition
        org = db.query(DynamicOrganization).filter_by(login="abandoned-ai-lab").first()
        assert org is not None
        assert org.is_active is False
        assert org.delta_status == "stale"

    finally:
        db.query(Repository).filter_by(id="test-stale-repo").delete()
        db.commit()
        db.close()


def test_rotational_organization_selection():
    """Verify that dynamic organizations are selected in round-robin fashion by last_synced_at."""
    db = SessionLocal()
    try:
        org1 = DynamicOrganization(
            id="org-1", login="org-one", is_active=True, delta_status="active", last_synced_at=None
        )
        org2 = DynamicOrganization(
            id="org-2", login="org-two", is_active=True, delta_status="active", last_synced_at=None
        )
        db.add_all([org1, org2])
        db.commit()

        selected = get_rotational_organizations(db, batch_size=2)
        assert len(selected) == 2
        assert {o.login for o in selected} == {"org-one", "org-two"}

    finally:
        db.close()


class _FakeHttpResp:
    def __init__(self, status: int, payload):
        self.status = status
        self._payload = payload

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def test_graphql_org_discovery_field_mapping_and_owner_affiliation():
    """Verify GraphQL query sets ownerAffiliations:[OWNER], uses typed vars, and maps all required fields."""
    import asyncio
    from unittest.mock import MagicMock
    from app.services.organization_intelligence import (
        GRAPHQL_URL,
        discover_dynamic_organizations_batch,
    )

    captured: dict = {}

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return _FakeHttpResp(200, {
            "data": {
                "org_0": {
                    "login": "openai",
                    "repositories": {
                        "nodes": [
                            {
                                "databaseId": 997390194,
                                "nameWithOwner": "openai/whisper",
                                "name": "whisper",
                                "owner": {"login": "openai"},
                                "url": "https://github.com/openai/whisper",
                                "description": "Robust Speech Recognition",
                                "primaryLanguage": {"name": "Python"},
                                "stargazerCount": 85000,
                                "forkCount": 10000,
                                "isArchived": True,
                                "isFork": False,
                                "createdAt": "2022-09-16T20:00:00Z",
                                "pushedAt": "2026-12-20T12:00:00Z",
                                "repositoryTopics": {
                                    "nodes": [
                                        {"topic": {"name": "speech-recognition"}},
                                        {"topic": {"name": "asr"}},
                                    ]
                                },
                            }
                        ]
                    },
                }
            }
        })

    sess = MagicMock()
    sess.post = MagicMock(side_effect=_fake_post)

    org = DynamicOrganization(id="org-openai", login="openai", is_active=True, delta_status="active")
    batches, advanceable = asyncio.run(
        discover_dynamic_organizations_batch(sess, [org], "mock-token", limit=25)
    )

    assert captured["url"] == GRAPHQL_URL
    assert "ownerAffiliations: [OWNER]" in captured["json"]["query"]
    assert "STARGAZERS" in captured["json"]["query"]
    assert captured["json"]["variables"] == {"login_0": "openai"}
    assert advanceable == ["org-openai"]
    assert len(batches) == 1 and len(batches[0]) == 1

    mapped = batches[0][0]
    assert mapped["id"] == 997390194
    assert mapped["full_name"] == "openai/whisper"
    assert mapped["name"] == "whisper"
    assert mapped["owner"] == {"login": "openai"}
    assert mapped["html_url"] == "https://github.com/openai/whisper"
    assert mapped["description"] == "Robust Speech Recognition"
    assert mapped["language"] == "Python"
    assert mapped["stargazers_count"] == 85000
    assert mapped["forks_count"] == 10000
    assert mapped["archived"] is True
    assert mapped["fork"] is False
    assert mapped["created_at"] == "2022-09-16T20:00:00Z"
    assert mapped["pushed_at"] == "2026-12-20T12:00:00Z"
    assert mapped["topics"] == ["speech-recognition", "asr"]
    assert mapped["_provenance"]["source"] == "dynamic_organization"
    assert mapped["_provenance"]["organization"] == "openai"


def test_graphql_http_200_partial_errors_trigger_per_org_rest_fallback():
    """
    HTTP 200 GraphQL response with:
      - org_0: success -> kept, no REST fallback
      - org_1: confirmed NOT_FOUND -> warning only, no REST fallback, marked advanceable
      - org_2: transient alias error -> triggers REST fallback; REST 503 leaves unadvanced
      - org_3: transient alias error -> triggers REST fallback; REST 200 advances
    """
    import asyncio
    from unittest.mock import MagicMock
    from app.services.organization_intelligence import discover_dynamic_organizations_batch

    orgs = [
        DynamicOrganization(id="id-ok", login="good-org"),
        DynamicOrganization(id="id-404", login="deleted-org"),
        DynamicOrganization(id="id-fail", login="flaky-org"),
        DynamicOrganization(id="id-rec", login="recovered-org"),
    ]
    rest_calls: list[str] = []

    def _fake_post(url, headers=None, json=None, timeout=None):
        return _FakeHttpResp(200, {
            "data": {
                "org_0": {
                    "login": "good-org",
                    "repositories": {
                        "nodes": [{
                            "databaseId": 101,
                            "nameWithOwner": "good-org/alpha",
                            "name": "alpha",
                            "owner": {"login": "good-org"},
                            "url": "https://github.com/good-org/alpha",
                            "stargazerCount": 500,
                            "forkCount": 10,
                            "isArchived": False,
                            "isFork": False,
                            "repositoryTopics": {"nodes": []},
                        }]
                    },
                },
                "org_1": None,
                "org_2": None,
                "org_3": None,
            },
            "errors": [
                {"type": "NOT_FOUND", "path": ["org_1"], "message": "Could not resolve to a RepositoryOwner with the login of 'deleted-org'."},
                {"type": "RATE_LIMITED", "path": ["org_2"], "message": "API rate limit exceeded"},
                {"type": "INTERNAL", "path": ["org_3"], "message": "Something went wrong"},
            ],
        })

    def _fake_get(url, headers=None, params=None, timeout=None):
        rest_calls.append(url)
        if "/flaky-org/" in url:
            return _FakeHttpResp(503, {"message": "Service Unavailable"})
        if "/recovered-org/" in url:
            return _FakeHttpResp(200, [{"full_name": "recovered-org/beta", "stargazers_count": 300}])
        raise AssertionError(f"Unexpected REST fallback call: {url}")

    sess = MagicMock()
    sess.post = MagicMock(side_effect=_fake_post)
    sess.get = MagicMock(side_effect=_fake_get)

    batches, advanceable = asyncio.run(
        discover_dynamic_organizations_batch(sess, orgs, "mock-token", limit=25)
    )

    assert len(rest_calls) == 2
    assert any("/flaky-org/repos" in u for u in rest_calls)
    assert any("/recovered-org/repos" in u for u in rest_calls)
    assert set(advanceable) == {"id-ok", "id-404", "id-rec"}
    assert "id-fail" not in advanceable
    found_names = {r["full_name"] for b in batches for r in b}
    assert found_names == {"good-org/alpha", "recovered-org/beta"}


def test_rest_org_fallback_paginates_and_sorts_locally_by_stars():
    """REST /users/{login}/repos fallback fetches up to 3 pages and sorts locally by stars DESC."""
    import asyncio
    from unittest.mock import MagicMock
    from app.services.organization_intelligence import _fetch_org_repos_rest_fallback

    pages_seen: list[int] = []

    def _fake_get(url, headers=None, params=None, timeout=None):
        page = (params or {})["page"]
        assert params["sort"] == "pushed"
        assert params["type"] == "owner"
        assert params["per_page"] == 100
        pages_seen.append(page)
        base = (page - 1) * 100
        items = [
            {"full_name": f"mega/repo-{base + i}", "stargazers_count": (page * 1000) + i}
            for i in range(100)
        ]
        return _FakeHttpResp(200, items)

    sess = MagicMock()
    sess.get = MagicMock(side_effect=_fake_get)
    org = DynamicOrganization(id="mega-1", login="mega")

    status, repos = asyncio.run(_fetch_org_repos_rest_fallback(sess, org, "mock-token", limit=5))
    assert status == "ok"
    assert pages_seen == [1, 2, 3]
    assert len(repos) == 5
    # Highest-star repos came from page 3 (3099..3095), proving local star sorting
    assert [r["stargazers_count"] for r in repos] == [3099, 3098, 3097, 3096, 3095]


def test_org_sync_advances_succeeded_and_confirmed_404_but_not_transient_failures(tmp_path):
    """
    End-to-end check inside ingestion.auto_discover_and_sync():
    `last_synced_at` advances for succeeded + confirmed NOT_FOUND/404 orgs,
    and remains NULL for transient failures.
    """
    import asyncio
    from unittest.mock import AsyncMock, patch
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.services import ingestion

    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'org_sync.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=test_engine)
    TestSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)

    db = TestSessionLocal()
    try:
        db.add_all([
            DynamicOrganization(id="sync-ok", login="ok-org", is_active=True, delta_status="active", last_synced_at=None),
            DynamicOrganization(id="sync-404", login="dead-org", is_active=True, delta_status="active", last_synced_at=None),
            DynamicOrganization(id="sync-err", login="err-org", is_active=True, delta_status="active", last_synced_at=None),
        ])
        db.commit()
    finally:
        db.close()

    async def _fake_batch(session, orgs, token, limit=25):
        assert limit == 25
        # ok-org succeeded, dead-org confirmed 404, err-org failed transiently
        return ([[{"full_name": "ok-org/tool", "stargazers_count": 400}]], ["sync-ok", "sync-404"])

    with patch("app.services.github_search.GITHUB_TOKEN", "mock-token"), \
         patch.object(ingestion, "SessionLocal", TestSessionLocal), \
         patch.object(ingestion, "search_top_repos", AsyncMock(return_value=[])), \
         patch.object(ingestion, "search_by_star_threshold", AsyncMock(return_value=[])), \
         patch.object(ingestion, "sync_dynamic_organizations", lambda _db: None), \
         patch.object(ingestion, "prune_dynamic_organizations", lambda _db: None), \
         patch.object(ingestion, "discover_dynamic_organizations_batch", side_effect=_fake_batch), \
         patch("app.services.ingestion.asyncio.sleep", AsyncMock()):
        asyncio.run(ingestion.auto_discover_and_sync(force=True))

    db = TestSessionLocal()
    try:
        ok_org = db.get(DynamicOrganization, "sync-ok")
        dead_org = db.get(DynamicOrganization, "sync-404")
        err_org = db.get(DynamicOrganization, "sync-err")
        assert ok_org is not None and ok_org.last_synced_at is not None
        assert dead_org is not None and dead_org.last_synced_at is not None
        assert err_org is not None and err_org.last_synced_at is None
    finally:
        db.close()
        test_engine.dispose()

