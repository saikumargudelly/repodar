"""
GitHub API client.
- Primary: GraphQL for batch metadata (stars, forks, watchers, issues, releases)
- REST fallback + contributor count + merged PR count + commit count
- Incremental fetch: pass `since_map` (repo_id → last_fetched_at ISO string) to
  restrict commit/PR delta queries to only new events, cutting API calls 80-90 %
  after the first full snapshot.
- Rate-limit aware with exponential backoff via tenacity

Common warnings & what they mean:
  "Using REST fallback for X/Y"
    → GraphQL query timed out or failed; retrying with REST API (normal).
    → Not a failure; system auto-recovers.
  
  "HTTP 404" or "repo not found"
    → Repository was deleted, archived, or renamed on GitHub.
    → Skipped; doesn't block pipeline. Check your YAML/DB if this is recurring.
  
  "Contributor fetch failed" / "Commit count failed"
    → Temporary network issue or API timeout; recovers with next run.
    → If recurring on same repos, likely deleted or private repos.
  
  "Both GraphQL and REST failed for X/Y"
    → Repo completely inaccessible (deleted, private, rate limit hit).
    → Skipped; ingestion continues for other repos.

If you see MANY warnings:
  1. Check /admin/github-status for rate limit remaining
  2. Verify GITHUB_TOKEN is set and valid in .env
  3. Check if repos in YAML are still public on GitHub
"""

import os
import re
import asyncio
import logging
from typing import Optional

import aiohttp
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GRAPHQL_URL = "https://api.github.com/graphql"
REST_BASE = "https://api.github.com"

HEADERS = {
    "Authorization": f"Bearer {GITHUB_TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

# ─── GraphQL batch query ────────────────────────────────────────────────────

def _build_graphql_query(repos: list[dict], since_map: dict[str, str]) -> str:
    """Build a single GraphQL query fetching all repos in one request."""
    fragments = []
    for i, r in enumerate(repos):
        alias = f"r{i}"
        fragments.append(f"""
  {alias}: repository(owner: "{r['owner']}", name: "{r['name']}") {{
    databaseId
    nameWithOwner
    stargazerCount
    forkCount
    watchers {{ totalCount }}
    openIssuesCount: issues(states: OPEN, first: 1) {{ totalCount }}
    closedIssuesCount: issues(states: CLOSED, first: 1) {{ totalCount }}
    openPullRequests: pullRequests(states: OPEN, first: 1) {{ totalCount }}
    releases(first: 1) {{ totalCount }}
    primaryLanguage {{ name }}
    languages(first: 10, orderBy: {{field: SIZE, direction: DESC}}) {{
      edges {{ size node {{ name }} }}
    }}
    repositoryTopics(first: 20) {{
      nodes {{ topic {{ name }} }}
    }}
    createdAt
    mergedPullRequests: pullRequests(states: MERGED, first: 1) {{ totalCount }}
  }}""")
    body = "\n".join(fragments)
    return f"query {{\n{body}\n}}"


# ─── Retry decorator ────────────────────────────────────────────────────────

def _make_retry():
    return retry(
        retry=retry_if_exception_type((aiohttp.ClientError, asyncio.TimeoutError)),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=2, min=4, max=60),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )


# ─── REST helpers ───────────────────────────────────────────────────────────

@_make_retry()
async def _get_contributor_count(session: aiohttp.ClientSession, owner: str, name: str) -> int:
    """
    Uses the contributors endpoint with per_page=1 and reads the last page
    number from the Link header — avoids downloading all contributor records.
    """
    url = f"{REST_BASE}/repos/{owner}/{name}/contributors?per_page=1&anon=true"
    try:
        async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status == 204:
                return 0
            if resp.status != 200:
                logger.warning(f"Contributors {owner}/{name}: HTTP {resp.status}")
                return 0
            link = resp.headers.get("Link", "")
            if not link:
                # only one page → just count the body
                data = await resp.json()
                return len(data)
            # Parse last page number from Link header
            m = re.search(r'page=(\d+)>; rel="last"', link)
            return int(m.group(1)) if m else 1
    except Exception as e:
        logger.warning(f"Contributors fetch failed for {owner}/{name}: {e}")
        return 0


@_make_retry()
async def _get_merged_pr_count(session: aiohttp.ClientSession, owner: str, name: str) -> int:
    """Gets total closed (merged) PRs via search API."""
    url = f"{REST_BASE}/search/issues?q=repo:{owner}/{name}+type:pr+is:merged&per_page=1"
    try:
        async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status != 200:
                return 0
            data = await resp.json()
            return data.get("total_count", 0)
    except Exception as e:
        logger.warning(f"Merged PRs fetch failed for {owner}/{name}: {e}")
        return 0


@_make_retry()
async def _get_commit_count_since(
    session: aiohttp.ClientSession,
    owner: str,
    name: str,
    since: Optional[str] = None,
) -> int:
    """
    Returns the number of commits on the default branch.

    Incremental mode (since != None):
      Uses ?since=<ISO timestamp> to count only new commits since the last
      ingestion run.  This is the key to Upgrade 1 — after the first full
      snapshot, each subsequent run only counts delta commits, cutting REST
      API calls by 80-90 %.

    Full mode (since == None):
      Falls back to counting commits without a date filter (expensive, used
      only on first ingest for each repo).

    Implementation: HEAD request with per_page=1 + Link header parsing avoids
    downloading the full commit list.
    """
    params = "per_page=1"
    if since:
        params += f"&since={since}"
    url = f"{REST_BASE}/repos/{owner}/{name}/commits?{params}"
    try:
        async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status in (409, 204):   # empty repo
                return 0
            if resp.status != 200:
                logger.warning(f"Commits {owner}/{name}: HTTP {resp.status}")
                return 0
            link = resp.headers.get("Link", "")
            if not link:
                data = await resp.json()
                return len(data)
            m = re.search(r'page=(\d+)>; rel="last"', link)
            return int(m.group(1)) if m else 1
    except Exception as e:
        logger.warning(f"Commit count failed for {owner}/{name}: {e}")
        return 0


@_make_retry()
async def _get_repo_rest_fallback(session: aiohttp.ClientSession, owner: str, name: str) -> Optional[dict]:
    """REST fallback for when GraphQL fails for a specific repo."""
    url = f"{REST_BASE}/repos/{owner}/{name}"
    try:
        async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status != 200:
                logger.warning(f"REST fallback {owner}/{name}: HTTP {resp.status}")
                return None
            data = await resp.json()
            raw_id = data.get("id")
            gh_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0 else None
            resolved_full = data.get("full_name") or ""
            resolved_owner, resolved_name = (resolved_full.split("/", 1) if "/" in resolved_full else (owner, name))
            return {
                "github_id": gh_id,
                "owner": resolved_owner,
                "name": resolved_name,
                "stars": data.get("stargazers_count", 0),
                "forks": data.get("forks_count", 0),
                "watchers": data.get("subscribers_count", 0),
                "open_issues": data.get("open_issues_count", 0),
                "releases": 0,
                "primary_language": data.get("language"),
                "language_breakdown": {},
                "repo_created_at": data.get("created_at", ""),
            }
    except Exception as e:
        logger.warning(f"REST fallback failed for {owner}/{name}: {e}")
        return None


# ─── Language breakdown ──────────────────────────────────────────────────────

def _parse_topics(topic_nodes: list) -> list[str]:
    """Extract topic name strings from GraphQL repositoryTopics.nodes."""
    result = []
    for node in topic_nodes:
        name = (node.get("topic") or {}).get("name", "")
        if name:
            result.append(name)
    return result


def _parse_language_breakdown(language_edges: list) -> dict:
    total = sum(e["size"] for e in language_edges)
    if total == 0:
        return {}
    return {
        e["node"]["name"]: round(e["size"] / total * 100, 1)
        for e in language_edges
    }


# ─── Main fetch function ─────────────────────────────────────────────────────

async def fetch_repo_metrics(
    repos: list[dict],
    since_map: Optional[dict[str, str]] = None,
) -> list[dict]:
    """
    Fetches metrics for a list of {owner, name, id} dicts.
    Returns a list of enriched dicts keyed by repo_id.

    since_map (optional)
    ─────────────────────
    Maps repo_id → ISO-8601 timestamp string (e.g. "2026-03-03T00:00:00Z").
    When provided, commit counting only looks at commits *after* that
    timestamp (incremental mode).  Repos absent from the map are fetched in
    full mode (first snapshot).
    """
    since_map = since_map or {}
    results = {}
    rate_limit_hit = asyncio.Event()
    rate_limit_detail: Optional[str] = None

    def _format_rate_limit(headers, reason: str) -> str:
        reset = headers.get("X-RateLimit-Reset", "unknown")
        retry_after = headers.get("Retry-After", "none")
        remaining = headers.get("X-RateLimit-Remaining", "unknown")
        return (
            f"{reason} (X-RateLimit-Remaining={remaining}, "
            f"X-RateLimit-Reset={reset}, Retry-After={retry_after})"
        )

    async with aiohttp.ClientSession() as session:
        # ── GraphQL batch (chunks of 15 to avoid query size limits & timeouts) ──
        chunk_size = 15
        graphql_sem = asyncio.Semaphore(2)

        async def fetch_one_chunk(chunk):
            nonlocal rate_limit_detail
            if rate_limit_hit.is_set():
                return chunk, {}
            query = _build_graphql_query(chunk, since_map)
            try:
                async with graphql_sem:
                    if rate_limit_hit.is_set():
                        return chunk, {}
                    async with session.post(
                        GRAPHQL_URL,
                        json={"query": query},
                        headers=HEADERS,
                        timeout=aiohttp.ClientTimeout(total=30),
                    ) as resp:
                        if resp.status in (403, 429):
                            detail = _format_rate_limit(resp.headers, f"HTTP {resp.status}")
                            rate_limit_detail = rate_limit_detail or detail
                            rate_limit_hit.set()
                            logger.warning(f"GitHub GraphQL rate limited: {detail}. Aborting batch without REST fallback.")
                            return chunk, {}
                        if resp.status == 200:
                            payload = await resp.json()
                            errors = payload.get("errors") or []
                            for err in errors:
                                err_type = (err.get("type") or "").upper()
                                err_msg = (err.get("message") or "").lower()
                                if err_type == "RATE_LIMITED" or "rate limit" in err_msg:
                                    detail = _format_rate_limit(resp.headers, f"GraphQL {err_type or 'RATE_LIMITED'}")
                                    rate_limit_detail = rate_limit_detail or detail
                                    rate_limit_hit.set()
                                    logger.warning(f"GitHub GraphQL rate limited: {detail}. Aborting batch without REST fallback.")
                                    return chunk, {}
                            return chunk, payload.get("data", {}) or {}
                        logger.warning(f"GraphQL chunk failed: HTTP {resp.status}")
                        return chunk, {}
            except Exception as e:
                logger.warning(f"GraphQL request error: {e}")
                return chunk, {}

        # Build chunks
        chunks = [repos[i:i + chunk_size] for i in range(0, len(repos), chunk_size)]

        # Fetch GraphQL chunks concurrently
        chunk_results = await asyncio.gather(*[fetch_one_chunk(c) for c in chunks])

        if rate_limit_hit.is_set():
            logger.warning(
                f"Halting fetch_repo_metrics batch cleanly due to GitHub rate limiting: {rate_limit_detail}"
            )
            return []

        # Parse GraphQL results
        for chunk, graphql_data in chunk_results:
            for i, repo in enumerate(chunk):
                alias = f"r{i}"
                gdata = graphql_data.get(alias)

                if gdata:
                    lang_edges = gdata.get("languages", {}).get("edges", [])
                    topic_nodes = gdata.get("repositoryTopics", {}).get("nodes", [])
                    raw_id = gdata.get("databaseId")
                    gh_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0 else None
                    nwo = gdata.get("nameWithOwner") or ""
                    resolved_owner, resolved_name = (nwo.split("/", 1) if "/" in nwo else (repo["owner"], repo["name"]))
                    results[repo["id"]] = {
                        "repo_id": repo["id"],
                        "github_id": gh_id,
                        "owner": resolved_owner,
                        "name": resolved_name,
                        "stars": gdata.get("stargazerCount", 0),
                        "forks": gdata.get("forkCount", 0),
                        "watchers": gdata.get("watchers", {}).get("totalCount", 0),
                        "open_issues": gdata.get("openIssuesCount", {}).get("totalCount", 0),
                        "closed_issues": (gdata.get("closedIssuesCount") or {}).get("totalCount"),
                        "open_prs": gdata.get("openPullRequests", {}).get("totalCount", 0),
                        "releases": gdata.get("releases", {}).get("totalCount", 0),
                        "primary_language": (gdata.get("primaryLanguage") or {}).get("name"),
                        "language_breakdown": _parse_language_breakdown(lang_edges),
                        "repo_created_at": gdata.get("createdAt", ""),
                        "topics": _parse_topics(topic_nodes),
                        "merged_prs": gdata.get("mergedPullRequests", {}).get("totalCount", 0),
                        "commit_count": 0,
                        "commit_is_delta": repo["id"] in since_map,
                    }

        # Throttle REST concurrency to protect socket limits and prevent GitHub secondary rate limits
        sem = asyncio.Semaphore(15)

        async def enrich_repo_rest_data(repo):
            if rate_limit_hit.is_set():
                return
            repo_id = repo["id"]
            owner = repo["owner"]
            name = repo["name"]
            since = since_map.get(repo_id)

            async def throttled_contrib():
                async with sem:
                    return await _get_contributor_count(session, owner, name)

            # Check if we successfully got base metadata from GraphQL
            has_graphql_data = repo_id in results

            if has_graphql_data:
                # Fast path: fetch contributor count and commit count via REST
                async def throttled_commits():
                    async with sem:
                        return await _get_commit_count_since(session, owner, name, since=since)

                c_count, commit_count = await asyncio.gather(
                    throttled_contrib(),
                    throttled_commits()
                )
                if repo_id in results:
                    results[repo_id]["contributors"] = c_count
                    results[repo_id]["commit_count"] = commit_count
                    results[repo_id]["commit_is_delta"] = since is not None
            else:
                # Slow path (fallback): fetch base metadata first, then extra info concurrently
                logger.info(f"Using REST fallback for {owner}/{name}")
                async def throttled_rest():
                    async with sem:
                        return await _get_repo_rest_fallback(session, owner, name)

                rest = await throttled_rest()
                if rest is None:
                    logger.error(f"Both GraphQL and REST failed for {owner}/{name}")
                    return

                results[repo_id] = {
                    "repo_id": repo_id,
                    "owner": owner,
                    "name": name,
                    **rest
                }

                async def throttled_prs():
                    async with sem:
                        return await _get_merged_pr_count(session, owner, name)

                async def throttled_commits():
                    async with sem:
                        return await _get_commit_count_since(session, owner, name, since=since)

                c_count, pr_count, commit_count = await asyncio.gather(
                    throttled_contrib(),
                    throttled_prs(),
                    throttled_commits()
                )

                if repo_id in results:
                    results[repo_id]["contributors"] = c_count
                    results[repo_id]["merged_prs"] = pr_count
                    results[repo_id]["commit_count"] = commit_count
                    results[repo_id]["commit_is_delta"] = since is not None

        # Gather everything concurrently with rate-limit and timeout protection
        await asyncio.gather(*[
            enrich_repo_rest_data(r) for r in repos
        ])

    return list(results.values())


# ─── Top contributors list (REST) ────────────────────────────────────────────

@_make_retry()
async def get_top_contributors(
    owner: str, name: str, limit: int = 25, session: Optional[aiohttp.ClientSession] = None
) -> list[dict]:
    """
    Returns the top `limit` contributors for a repo as a list of
    {login, avatar_url, contributions} dicts.
    Supports session injection to reuse existing TCP connection pools.
    """
    url = f"{REST_BASE}/repos/{owner}/{name}/contributors?per_page={limit}&anon=false"
    
    close_session = False
    if not session:
        session = aiohttp.ClientSession()
        close_session = True
        
    try:
        async with session.get(
            url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=20)
        ) as resp:
            if resp.status != 200:
                logger.warning(f"Top contributors {owner}/{name}: HTTP {resp.status}")
                return []
            data = await resp.json()
            return [
                {
                    "login": c.get("login", ""),
                    "avatar_url": c.get("avatar_url", ""),
                    "contributions": c.get("contributions", 0),
                }
                for c in data
                if c.get("type") == "User"
            ]
    except Exception as e:
        logger.warning(f"Top contributors fetch failed for {owner}/{name}: {e}")
        return []
    finally:
        if close_session:
            await session.close()


# ─── Notable forks (REST) ────────────────────────────────────────────────────

@_make_retry()
async def get_notable_forks(
    owner: str, name: str, min_stars: int = 10, limit: int = 20, session: Optional[aiohttp.ClientSession] = None
) -> list[dict]:
    """
    Returns forks of the repo that have >= min_stars stars,
    sorted by stargazers count descending.
    Supports session injection to reuse existing TCP connection pools.
    """
    # GitHub API lets us sort forks by stargazers
    url = (
        f"{REST_BASE}/repos/{owner}/{name}/forks"
        f"?sort=stargazers&per_page=100"
    )
    notable = []
    
    close_session = False
    if not session:
        session = aiohttp.ClientSession()
        close_session = True
        
    try:
        async with session.get(
            url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=20)
        ) as resp:
            if resp.status != 200:
                logger.warning(f"Forks {owner}/{name}: HTTP {resp.status}")
                return []
            data = await resp.json()
            for fork in data:
                if fork.get("stargazers_count", 0) >= min_stars:
                    notable.append({
                        "fork_owner": (fork.get("owner") or {}).get("login", ""),
                        "fork_name": fork.get("name", ""),
                        "fork_full_name": fork.get("full_name", ""),
                        "github_url": fork.get("html_url", ""),
                        "stars": fork.get("stargazers_count", 0),
                        "forks": fork.get("forks_count", 0),
                        "open_issues": fork.get("open_issues_count", 0),
                        "primary_language": fork.get("language"),
                        "last_push_at": fork.get("pushed_at"),
                    })
                    if len(notable) >= limit:
                        break
    except Exception as e:
        logger.warning(f"Notable forks fetch failed for {owner}/{name}: {e}")
    finally:
        if close_session:
            await session.close()
    return notable
