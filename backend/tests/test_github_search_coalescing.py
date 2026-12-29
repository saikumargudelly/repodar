"""
Slice 1 tests for GitHub Search query deduplication (`sort=updated` removal),
`OR` topic coalescing (`in:topics`), distinct HTTP 422 validation fallback,
and `incomplete_results` telemetry.
"""

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services import github_search


def _make_repo_catalog() -> list[dict]:
    """Deterministic multi-topic repository catalog spanning 10..5,000 stars."""
    topics_pool = [
        "http", "http3", "tcp", "quic",
        "websocket", "grpc", "graphql", "rest-api",
        "reverse-proxy", "load-balancer", "dns", "tls",
    ]
    catalog: list[dict] = []
    # 36 repos with >= 50 stars (3 per topic, plus cross-topic overlap)
    for idx in range(36):
        primary_t = topics_pool[idx % len(topics_pool)]
        secondary_t = topics_pool[(idx + 3) % len(topics_pool)]
        stars = 5000 - (idx * 110)  # 5000 down to 1150 (all >= 50 and >= 100)
        catalog.append({
            "full_name": f"org-high/repo-{idx:02d}",
            "stargazers_count": stars,
            "topics": [primary_t, secondary_t],
            "updated_seq": idx,
        })
    # 18 breakout/low-star repos with 10..49 stars (below 7d min_stars=50, >= floor=10)
    for idx in range(18):
        t = topics_pool[idx % len(topics_pool)]
        stars = 49 - (idx * 2)  # 49 down to 15
        catalog.append({
            "full_name": f"org-low/breakout-{idx:02d}",
            "stargazers_count": stars,
            "topics": [t],
            "updated_seq": 1000 + idx,
        })
    return catalog


def _simulate_github_index(catalog: list[dict], query: str, sort: str, per_page: int = 100) -> list[dict]:
    """
    Simulate GitHub `/search/repositories` filtering & sorting for both legacy
    `topic:<t> ...` queries and coalesced `"t1" OR "t2" ... in:topics ...` queries.
    """
    import re

    m_stars = re.search(r"stars:>=(\d+)", query)
    min_stars = int(m_stars.group(1)) if m_stars else 0

    if " in:topics" in query:
        clause = query.split(" in:topics", 1)[0]
        wanted_topics = {
            tok.strip().strip('"')
            for tok in clause.split(" OR ")
            if tok.strip()
        }
    else:
        m_topic = re.search(r"topic:([^\s]+)", query)
        wanted_topics = {m_topic.group(1)} if m_topic else set()

    matched = [
        dict(r)
        for r in catalog
        if r["stargazers_count"] >= min_stars
        and (not wanted_topics or bool(set(r["topics"]) & wanted_topics))
    ]
    if sort == "updated":
        matched.sort(key=lambda r: (r["updated_seq"], r["stargazers_count"]), reverse=True)
    else:
        matched.sort(key=lambda r: r["stargazers_count"], reverse=True)
    return matched[:per_page]


def _legacy_dual_sort_replay(catalog: list[dict], topics: list[str], period: str, limit: int) -> list[dict]:
    """Reference replay of legacy `_fetch_search` WITH 12x2 `sort=stars` + `sort=updated`."""
    min_stars = github_search.MIN_STARS_SEARCH.get(period, 50)
    floor = max(10, min_stars // 5)
    short = period in {"7d", "30d"}
    batches: list[list[dict]] = []
    for t in topics:
        batches.append(_simulate_github_index(catalog, f"{t} pushed:>=2026-12-22 stars:>={min_stars}", "stars"))
        if short:
            batches.append(_simulate_github_index(catalog, f"{t} pushed:>=2026-12-22 stars:>={floor}", "updated"))

    seen: dict[str, dict] = {}
    for batch in batches:
        for repo in batch:
            fn = repo["full_name"]
            if fn not in seen or repo["stargazers_count"] > seen[fn]["stargazers_count"]:
                seen[fn] = dict(repo)
    return sorted(seen.values(), key=lambda r: r["stargazers_count"], reverse=True)[:limit]


def test_fetch_search_sort_updated_equivalence_and_sparse_cases():
    """
    1. Dense union (`|U_stars| >= limit`): coalesced `sort=stars`-only `_fetch_search`
       fires 3 calls (instead of 24) and yields the exact same top-`limit` repos as
       legacy 24-call dual-sort (`7d` and `30d`).
    2. Sparse union (`|U_stars| < limit`): documents and verifies that legacy
       dual-sort padded trailing slots with `< min_stars` repos while `sort=stars`-only
       returns strictly `>= min_stars` repos.
    """
    catalog = _make_repo_catalog()
    topics = [
        "topic:http", "topic:http3", "topic:tcp", "topic:quic",
        "topic:websocket", "topic:grpc", "topic:graphql", "topic:rest-api",
        "topic:reverse-proxy", "topic:load-balancer", "topic:dns", "topic:tls",
    ]

    recorded_calls: list[tuple[str, str]] = []

    def _make_mock(active_catalog: list[dict]):
        async def _mock_fn(session, query, sort="stars", per_page=100, **kwargs):
            recorded_calls.append((query, sort))
            return _simulate_github_index(active_catalog, query, sort=sort, per_page=per_page)
        return _mock_fn

    # Case 1: Dense union on 7d (36 unique repos >= 50 stars, limit=25)
    legacy_dense = _legacy_dual_sort_replay(catalog, topics, period="7d", limit=25)
    recorded_calls.clear()
    with patch.object(github_search, "_search_api", side_effect=_make_mock(catalog)):
        coalesced_dense = asyncio.run(github_search._fetch_search("7d", limit=25, topics=topics))

    assert len(recorded_calls) == 3  # 12 topics / 4 per OR group = 3 calls (down from 24)
    assert all(sort == "stars" for _, sort in recorded_calls)
    assert all(" in:topics " in q for q, _ in recorded_calls)
    assert [r["full_name"] for r in coalesced_dense] == [r["full_name"] for r in legacy_dense]
    assert len(coalesced_dense) == 25
    assert all(r["stargazers_count"] >= 50 for r in coalesced_dense)

    # Dense union on 30d (min_stars=100, limit=20)
    legacy_30d = _legacy_dual_sort_replay(catalog, topics, period="30d", limit=20)
    recorded_calls.clear()
    with patch.object(github_search, "_search_api", side_effect=_make_mock(catalog)):
        coalesced_30d = asyncio.run(github_search._fetch_search("30d", limit=20, topics=topics))
    assert len(recorded_calls) == 3
    assert [r["full_name"] for r in coalesced_30d] == [r["full_name"] for r in legacy_30d]

    # Case 2: Sparse union (only 3 repos have >= 50 stars, limit=10)
    sparse_catalog = [r for r in catalog if r["stargazers_count"] < 50][:10] + [
        r for r in catalog if r["stargazers_count"] >= 50
    ][:3]

    legacy_sparse = _legacy_dual_sort_replay(sparse_catalog, topics, period="7d", limit=10)
    assert len(legacy_sparse) == 10
    assert [r["full_name"] for r in legacy_sparse[:3]] == [
        "org-high/repo-00", "org-high/repo-01", "org-high/repo-02"
    ]
    assert all(10 <= r["stargazers_count"] < 50 for r in legacy_sparse[3:])

    with patch.object(github_search, "_search_api", side_effect=_make_mock(sparse_catalog)):
        coalesced_sparse = asyncio.run(github_search._fetch_search("7d", limit=10, topics=topics))

    assert [r["full_name"] for r in coalesced_sparse] == [
        "org-high/repo-00", "org-high/repo-01", "org-high/repo-02"
    ]


def test_coalesce_topic_groups_bounds_and_sanitization():
    """
    Verify <= 4 terms (<= 3 OR operators), <= 220 char splitting, phrase quoting,
    deduplication, qualifier-injection rejection, and full 904-topic corpus safety.
    """
    noisy_topics = [
        "topic:machine-learning",
        "MACHINE-LEARNING",           # duplicate after normalization
        "deep-learning",
        "org:malicious-org",          # qualifier injection -> rejected
        "is:private",                 # qualifier injection -> rejected
        "bad topic with spaces",      # invalid whitespace -> rejected
        "or",                         # reserved boolean -> rejected
        "and",                        # reserved boolean -> rejected
        "not",                        # reserved boolean -> rejected
        "topic:llm-inference",
        "topic:rag",
        "topic:vector-database",
    ]
    suffix = "pushed:>=2026-12-22 stars:>=50"
    groups = github_search._coalesce_topic_groups(
        noisy_topics, qualifier_suffix=suffix, max_terms=4, max_chars=220
    )
    assert groups == [
        ["machine-learning", "deep-learning", "llm-inference", "rag"],
        ["vector-database"],
    ]

    q0 = github_search._build_coalesced_topic_query(groups[0], suffix)
    assert q0 == (
        '"machine-learning" OR "deep-learning" OR "llm-inference" OR "rag" '
        "in:topics pushed:>=2026-12-22 stars:>=50"
    )
    assert q0.count(" OR ") == 3
    assert len(q0) <= 220

    # Verify max_chars splitting when long topic slugs would exceed budget
    long_topics = [f"topic:{'a' * 45}-{i}" for i in range(4)]
    split_groups = github_search._coalesce_topic_groups(
        long_topics, qualifier_suffix=suffix, max_terms=4, max_chars=160
    )
    assert len(split_groups) == 2
    for g in split_groups:
        built = github_search._build_coalesced_topic_query(g, suffix)
        assert len(built) <= 160

    # Corpus audit: every curated topic in VERTICAL_TOPIC_QUERIES + AI_TOPIC_QUERIES
    all_corpora = [("ai_ml_default", github_search.AI_TOPIC_QUERIES)] + list(
        github_search.VERTICAL_TOPIC_QUERIES.items()
    )
    for vertical_name, topic_list in all_corpora:
        unique_expected = len({t.replace("topic:", "").strip().lower() for t in topic_list})
        corpora_groups = github_search._coalesce_topic_groups(
            topic_list, qualifier_suffix="pushed:>=2026-12-22 stars:>=25000"
        )
        flattened = [slug for g in corpora_groups for slug in g]
        assert len(flattened) == unique_expected, f"Dropped curated topic in {vertical_name}"
        for g in corpora_groups:
            assert 1 <= len(g) <= 4
            built = github_search._build_coalesced_topic_query(g, "pushed:>=2026-12-22 stars:>=25000")
            assert built.count(" OR ") <= 3
            assert len(built) <= 220


class _FakeHttpResp:
    def __init__(self, status: int, payload: dict | None = None, headers: dict | None = None):
        self.status = status
        self._payload = payload or {}
        self.headers = headers or {}

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def test_fetch_search_422_falls_back_to_single_topics_while_empty_200_does_not():
    """
    - Group 1 (`a..d`) returns HTTP 422 -> raises `GitHubSearchValidationError` inside
      `_fetch_search` and falls back to 4 individual `topic:<slug>` queries.
    - Group 2 (`e..h`) returns HTTP 200 with `items: []` -> does NOT trigger fallback.
    - Direct `_search_api(..., raise_on_422=False)` still returns `[]` for backward compat.
    """
    topics = [f"topic:tag-{c}" for c in ("a", "b", "c", "d", "e", "f", "g", "h")]
    seen_queries: list[str] = []

    def _fake_get(url, headers=None, params=None, timeout=None):
        q = (params or {}).get("q", "")
        seen_queries.append(q)
        if '"tag-a" OR "tag-b" OR "tag-c" OR "tag-d" in:topics' in q:
            return _FakeHttpResp(422, {"message": "Validation Failed"})
        if '"tag-e" OR "tag-f" OR "tag-g" OR "tag-h" in:topics' in q:
            return _FakeHttpResp(200, {"total_count": 0, "incomplete_results": False, "items": []})
        if q.startswith("topic:tag-"):
            slug = q.split()[0].split("topic:")[1]
            return _FakeHttpResp(200, {
                "total_count": 1,
                "incomplete_results": False,
                "items": [{"full_name": f"fallback/{slug}", "stargazers_count": 200}],
            })
        raise AssertionError(f"Unexpected query: {q}")

    fake_session = MagicMock()
    fake_session.get = MagicMock(side_effect=_fake_get)
    fake_session.__aenter__ = AsyncMock(return_value=fake_session)
    fake_session.__aexit__ = AsyncMock(return_value=False)

    with patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock()), \
         patch("app.services.github_search.aiohttp.ClientSession", return_value=fake_session):
        results = asyncio.run(github_search._fetch_search("7d", limit=20, topics=topics))

    # 2 coalesced queries + 4 fallback queries for Group 1 + 0 fallback queries for Group 2 = 6 total
    assert len(seen_queries) == 6
    assert sum(1 for q in seen_queries if q.startswith("topic:tag-")) == 4
    assert not any(q.startswith("topic:tag-e") for q in seen_queries)
    assert {r["full_name"] for r in results} == {
        "fallback/tag-a", "fallback/tag-b", "fallback/tag-c", "fallback/tag-d"
    }

    # Direct `_search_api` default (`raise_on_422=False`) preserves `[]` return on 422
    direct_sess = MagicMock()
    direct_sess.get = MagicMock(return_value=_FakeHttpResp(422, {"message": "Validation Failed"}))
    with patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock()):
        assert asyncio.run(github_search._search_api(direct_sess, "invalid query")) == []
        with pytest.raises(github_search.GitHubSearchValidationError):
            asyncio.run(github_search._search_api(direct_sess, "invalid query", raise_on_422=True))


def test_search_api_logs_incomplete_results(caplog):
    """Verify `_search_api` logs a WARNING when GitHub reports `incomplete_results: True`."""
    sess_incomplete = MagicMock()
    sess_incomplete.get = MagicMock(return_value=_FakeHttpResp(
        200,
        {
            "total_count": 9999,
            "incomplete_results": True,
            "items": [{"full_name": "org/partial-repo", "stargazers_count": 500}],
        },
    ))

    with caplog.at_level(logging.WARNING, logger="app.services.github_search"), \
         patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock()):
        items = asyncio.run(github_search._search_api(sess_incomplete, '"http" in:topics stars:>=50'))

    assert items == [{"full_name": "org/partial-repo", "stargazers_count": 500}]
    assert any("incomplete_results=True" in rec.message for rec in caplog.records)

    caplog.clear()
    sess_complete = MagicMock()
    sess_complete.get = MagicMock(return_value=_FakeHttpResp(
        200,
        {
            "total_count": 1,
            "incomplete_results": False,
            "items": [{"full_name": "org/complete-repo", "stargazers_count": 500}],
        },
    ))
    with caplog.at_level(logging.WARNING, logger="app.services.github_search"), \
         patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock()):
        asyncio.run(github_search._search_api(sess_complete, '"http" in:topics stars:>=50'))

    assert not any("incomplete_results=True" in rec.message for rec in caplog.records)
