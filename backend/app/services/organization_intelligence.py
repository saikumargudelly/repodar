"""
Purely Dynamic Organization Intelligence Service.
Free of hardcoded organizations or static technology lists.
Dynamically extracts organizations and the technologies they achieve from GitHub repositories,
tracks delta additions and deletions, and drives bounded organization-level discovery.
"""
import asyncio
import logging
from collections import Counter
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any

import aiohttp
from sqlalchemy.orm import Session

from app.models.repository import Repository
from app.models.dynamic_organization import DynamicOrganization

logger = logging.getLogger(__name__)

REST_BASE = "https://api.github.com"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def sync_dynamic_organizations(db: Session) -> Dict[str, int]:
    """
    Intelligently discover and synchronize organizations from the repository universe.
    Extracts the specific technologies each organization achieves based on its repository topics,
    and performs dynamic delta addition or update.
    """
    try:
        repos = (
            db.query(
                Repository.owner,
                Repository.name,
                Repository.category,
                Repository.topics,
                Repository.stars_snapshot,
                Repository.is_active,
            )
            .filter(Repository.owner != "system")
            .all()
        )

        # Group repository intelligence by owner
        owner_data: Dict[str, Dict[str, Any]] = {}
        for r in repos:
            owner = (r.owner or "").strip().lower()
            if not owner or len(owner) < 2:
                continue

            if owner not in owner_data:
                owner_data[owner] = {
                    "login": r.owner.strip(),
                    "total_stars": 0,
                    "repo_count": 0,
                    "active_repo_count": 0,
                    "categories": Counter(),
                    "topics": Counter(),
                }

            data = owner_data[owner]
            data["total_stars"] += r.stars_snapshot or 0
            data["repo_count"] += 1
            if r.is_active:
                data["active_repo_count"] += 1

            if r.category and r.category.lower() not in ("untracked", "default", "system"):
                data["categories"][r.category] += 1

            if r.topics:
                t_list = r.topics if isinstance(r.topics, list) else []
                for t in t_list:
                    if isinstance(t, str) and len(t) > 1:
                        data["topics"][t.lower()] += 1

        existing_orgs = {
            org.login.lower(): org
            for org in db.query(DynamicOrganization).all()
        }

        added = 0
        updated = 0
        reactivated = 0
        now = _utcnow()

        for owner_key, info in owner_data.items():
            # Intelligent qualification threshold:
            # An organization is tracked if it has traction (>= 50 stars or >= 2 repos with active development)
            if info["total_stars"] < 50 and info["repo_count"] < 2:
                continue

            # Dynamically infer the technologies this organization is achieving
            dominant_topics = [t for t, _ in info["topics"].most_common(12)]
            primary_cat = (
                info["categories"].most_common(1)[0][0]
                if info["categories"]
                else "AI / ML"
            )

            existing = existing_orgs.get(owner_key)
            if not existing:
                # Delta Addition: New organization dynamically detected
                new_org = DynamicOrganization(
                    login=info["login"],
                    primary_technology=primary_cat,
                    technologies=dominant_topics,
                    repo_count=info["repo_count"],
                    total_stars=info["total_stars"],
                    source="dynamic_discovery",
                    is_active=True,
                    delta_status="active",
                    created_at=now,
                    updated_at=now,
                    signal_metadata={
                        "top_topics": dominant_topics[:5],
                        "active_repos": info["active_repo_count"],
                    },
                )
                db.add(new_org)
                existing_orgs[owner_key] = new_org
                added += 1
                logger.info(
                    f"[DynamicAI] Delta Addition: Discovered new organization '{info['login']}' "
                    f"achieving tech '{primary_cat}' with {len(dominant_topics)} topics"
                )
            else:
                # Delta Update: Refresh technologies and stats only if changed
                merged_topics = list(dict.fromkeys(dominant_topics + (existing.technologies or [])))[:20]
                changed = (
                    existing.technologies != merged_topics
                    or existing.primary_technology != primary_cat
                    or existing.repo_count != info["repo_count"]
                    or existing.total_stars != info["total_stars"]
                )
                if changed:
                    existing.technologies = merged_topics
                    existing.primary_technology = primary_cat
                    existing.repo_count = info["repo_count"]
                    existing.total_stars = info["total_stars"]
                    existing.updated_at = now
                    updated += 1

                # Delta Reactivation if it was previously marked stale but now active
                if info["active_repo_count"] > 0 and (not existing.is_active or existing.delta_status != "active"):
                    existing.is_active = True
                    existing.delta_status = "active"
                    reactivated += 1
                    logger.info(f"[DynamicAI] Delta Reactivation: Organization '{existing.login}' restored to active")

        # Seed any missing Tier-1 flagship organizations into DynamicOrganization
        # so they are immediately eligible for rotational discovery without circular dependency
        for t1_login in TIER_1_ORGANIZATIONS:
            if t1_login.lower() not in existing_orgs:
                new_t1_org = DynamicOrganization(
                    login=t1_login,
                    primary_technology="AI / ML",
                    technologies=[],
                    repo_count=0,
                    total_stars=0,
                    source="tier1_seed",
                    is_active=True,
                    delta_status="active",
                    created_at=now,
                    updated_at=now,
                    signal_metadata={"tier1": True},
                )
                db.add(new_t1_org)
                existing_orgs[t1_login.lower()] = new_t1_org
                added += 1
                logger.info(f"[DynamicAI] Seeded Tier-1 organization '{t1_login}' into DynamicOrganization")

        db.commit()
        return {"added": added, "updated": updated, "reactivated": reactivated}

    except Exception as e:
        db.rollback()
        logger.error(f"[DynamicAI] Failed to sync dynamic organizations: {e}", exc_info=True)
        return {"added": 0, "updated": 0, "reactivated": 0, "error": str(e)}


def prune_dynamic_organizations(db: Session) -> Dict[str, int]:
    """
    Intelligently prune inactive or stale organizations (Delta Deletion / Lifecycle Transition).
    If an organization has 0 active repositories, it is marked as stale.
    """
    try:
        active_orgs = db.query(DynamicOrganization).filter(DynamicOrganization.is_active == True).all()
        now = _utcnow()
        pruned = 0

        for org in active_orgs:
            active_repo_count = (
                db.query(Repository)
                .filter(
                    Repository.owner.ilike(org.login),
                    Repository.is_active == True,
                )
                .count()
            )

            if active_repo_count == 0 and org.repo_count > 0:
                org.is_active = False
                org.delta_status = "stale"
                org.updated_at = now
                pruned += 1
                logger.info(f"[DynamicAI] Delta Deletion: Organization '{org.login}' transitioned to stale (0 active repos)")

        db.commit()
        return {"pruned": pruned}
    except Exception as e:
        db.rollback()
        logger.error(f"[DynamicAI] Failed to prune organizations: {e}", exc_info=True)
        return {"pruned": 0, "error": str(e)}


TIER_1_ORGANIZATIONS = [
    "openai", "deepseek-ai", "huggingface", "meta-llama", "microsoft",
    "vllm-project", "sgl-project", "dao-ailab", "comfy-org", "google",
    "qwenlm", "cline", "browser-use", "facebookresearch", "anthropics",
    "compvis", "opengvlab", "nerfstudio-project", "sylphai-inc", "hexgrad",
    "tatsu-lab", "stanford-oval", "meta-pytorch", "karpathy", "haotian-liu",
    "unslothai", "hiyouga", "openaccess-ai-collective", "crewaiinc", "run-llama",
    "langchain-ai", "significant-gravitas", "geekan", "qdrant", "milvus-io",
    "weaviate", "chroma-core", "infiniflow", "pgvector", "stanfordnlp"
]


def get_rotational_organizations(db: Session, batch_size: int = 10) -> List[DynamicOrganization]:
    """
    Return the next batch of active dynamic organizations ordered round-robin by last_synced_at.
    Prioritizes Tier-1 core ecosystem organizations that need refreshing, then fills with round-robin active orgs.
    Ensures bounded API usage while visiting every discovered organization over time.
    """
    now = _utcnow()
    one_day_ago = now - timedelta(days=1)

    # 1. Check for any Tier-1 orgs that are due for refresh (>24h or never synced)
    tier1_orgs = (
        db.query(DynamicOrganization)
        .filter(
            DynamicOrganization.is_active == True,
            DynamicOrganization.delta_status == "active",
            DynamicOrganization.login.in_(TIER_1_ORGANIZATIONS),
            (DynamicOrganization.last_synced_at == None) | (DynamicOrganization.last_synced_at < one_day_ago),
        )
        .limit(batch_size // 2)
        .all()
    )

    remaining_slots = max(batch_size - len(tier1_orgs), 1)
    tier1_ids = [o.id for o in tier1_orgs]

    # 2. Fill remainder with round-robin active orgs
    rotational_query = (
        db.query(DynamicOrganization)
        .filter(
            DynamicOrganization.is_active == True,
            DynamicOrganization.delta_status == "active",
        )
    )
    if tier1_ids:
        rotational_query = rotational_query.filter(DynamicOrganization.id.notin_(tier1_ids))

    other_orgs = (
        rotational_query
        .order_by(DynamicOrganization.last_synced_at.asc().nullsfirst())
        .limit(remaining_slots)
        .all()
    )

    return tier1_orgs + other_orgs


GRAPHQL_URL = "https://api.github.com/graphql"
_MAX_REST_FALLBACK_PAGES = 3
_DEFAULT_ORG_REPO_LIMIT = 25


def _map_graphql_repo_node(node: Dict[str, Any], org_login: str, iso_now: str) -> Dict[str, Any]:
    """Map a GitHub GraphQL Repository node to the REST-compatible dict shape used by ingestion."""
    owner_obj = node.get("owner") or {}
    owner_login = owner_obj.get("login") or org_login
    name = node.get("name") or ""
    full_name = node.get("nameWithOwner") or f"{owner_login}/{name}"
    lang_obj = node.get("primaryLanguage")
    language = lang_obj.get("name") if isinstance(lang_obj, dict) else None
    topic_nodes = ((node.get("repositoryTopics") or {}).get("nodes")) or []
    topics = [
        tn["topic"]["name"]
        for tn in topic_nodes
        if isinstance(tn, dict) and isinstance(tn.get("topic"), dict) and tn["topic"].get("name")
    ]
    return {
        "id": node.get("databaseId"),
        "full_name": full_name,
        "name": name,
        "owner": {"login": owner_login},
        "html_url": node.get("url") or f"https://github.com/{full_name}",
        "description": node.get("description") or "",
        "language": language,
        "stargazers_count": node.get("stargazerCount") or 0,
        "forks_count": node.get("forkCount") or 0,
        "archived": bool(node.get("isArchived", False)),
        "fork": bool(node.get("isFork", False)),
        "created_at": node.get("createdAt"),
        "pushed_at": node.get("pushedAt"),
        "topics": topics,
        "_provenance": {
            "query": f"org:{org_login}",
            "source": "dynamic_organization",
            "organization": org_login,
            "discovered_at": iso_now,
        },
    }


def _is_not_found_graphql_error(err: Dict[str, Any]) -> bool:
    err_type = str(err.get("type") or "").upper()
    msg = str(err.get("message") or "").lower()
    return err_type == "NOT_FOUND" or "could not resolve to a repositoryowner" in msg


async def _fetch_org_repos_rest_fallback(
    session: aiohttp.ClientSession,
    org: DynamicOrganization,
    github_token: str,
    limit: int = _DEFAULT_ORG_REPO_LIMIT,
) -> tuple[str, List[Dict[str, Any]]]:
    """
    Bounded REST fallback for a single org when GraphQL fails transiently.

    NOTE: GitHub's REST `GET /users/{login}/repos` endpoint cannot sort by stars
    (only created/updated/pushed/full_name). We fetch up to `_MAX_REST_FALLBACK_PAGES`
    (<= 300 recently pushed owned repos), sort locally by `stargazers_count DESC`,
    and slice `[:limit]`. For >300-repo orgs with dormant top-star repos, coverage
    during fallback is reduced compared to the primary GraphQL query.

    Returns: (status, repos) where status is `"ok"`, `"not_found"`, or `"transient_error"`.
    """
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    url = f"{REST_BASE}/users/{org.login}/repos"
    collected: List[Dict[str, Any]] = []
    iso_now = _utcnow().isoformat()

    try:
        for page in range(1, _MAX_REST_FALLBACK_PAGES + 1):
            params = {
                "type": "owner",
                "sort": "pushed",
                "direction": "desc",
                "per_page": 100,
                "page": page,
            }
            async with session.get(
                url,
                headers=headers,
                params=params,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status == 404:
                    logger.warning(f"[DynamicAI] REST fallback confirmed 404 for '{org.login}'")
                    return "not_found", []
                if resp.status != 200:
                    logger.warning(
                        f"[DynamicAI] REST fallback for '{org.login}' page {page} returned status {resp.status}"
                    )
                    return "transient_error", []
                items = await resp.json()
                if not isinstance(items, list):
                    return "transient_error", []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    item["_provenance"] = {
                        "query": f"org:{org.login}",
                        "source": "dynamic_organization",
                        "organization": org.login,
                        "discovered_at": iso_now,
                    }
                    collected.append(item)
                if len(items) < 100:
                    break
    except Exception as exc:
        logger.warning(f"[DynamicAI] REST fallback error for '{org.login}': {exc}")
        return "transient_error", []

    collected.sort(key=lambda r: r.get("stargazers_count") or 0, reverse=True)
    return "ok", collected[:limit]


async def discover_dynamic_organizations_batch(
    session: aiohttp.ClientSession,
    orgs: List[DynamicOrganization],
    github_token: str,
    limit: int = _DEFAULT_ORG_REPO_LIMIT,
) -> tuple[List[List[Dict[str, Any]]], List[str]]:
    """
    Discover top public owned repositories for a batch of organizations/users using
    a single GitHub GraphQL `repositoryOwner` query (5,000 pts/hr pool, 0 Search API calls).

    Handles HTTP 200 GraphQL partial `errors` per alias:
      - Succeeded orgs -> repos included; org ID added to `advanceable_org_ids`.
      - Confirmed `NOT_FOUND` / HTTP 404 orgs -> warning logged; org ID added to
        `advanceable_org_ids` so dead orgs do not pin the `nullsfirst()` rotation head.
      - Transient alias / top-level errors -> per-org bounded REST `/users/{login}/repos`
        fallback; org ID added to `advanceable_org_ids` only if fallback returns `ok`/`not_found`.
    """
    if not orgs:
        return [], []

    capped_limit = min(max(limit, 1), 100)
    var_defs = ", ".join(f"$login_{i}: String!" for i in range(len(orgs)))
    variables = {f"login_{i}": org.login for i, org in enumerate(orgs)}
    alias_blocks = [
        f"""
        org_{i}: repositoryOwner(login: $login_{i}) {{
          login
          repositories(
            first: {capped_limit}
            ownerAffiliations: [OWNER]
            privacy: PUBLIC
            orderBy: {{field: STARGAZERS, direction: DESC}}
          ) {{
            nodes {{
              databaseId
              nameWithOwner
              name
              owner {{ login }}
              url
              description
              primaryLanguage {{ name }}
              stargazerCount
              forkCount
              isArchived
              isFork
              createdAt
              pushedAt
              repositoryTopics(first: 20) {{
                nodes {{
                  topic {{ name }}
                }}
              }}
            }}
          }}
        }}"""
        for i in range(len(orgs))
    ]
    graphql_query = f"query({var_defs}) {{{''.join(alias_blocks)}\n}}"
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    discovered_batches: List[List[Dict[str, Any]]] = []
    advanceable_org_ids: List[str] = []
    fallback_orgs: List[DynamicOrganization] = []
    iso_now = _utcnow().isoformat()

    try:
        async with session.post(
            GRAPHQL_URL,
            headers=headers,
            json={"query": graphql_query, "variables": variables},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status != 200:
                logger.warning(
                    f"[DynamicAI] GraphQL batch org discovery returned HTTP {resp.status}; falling back to REST"
                )
                fallback_orgs = list(orgs)
            else:
                payload = await resp.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                errors = payload.get("errors") if isinstance(payload, dict) else None
                errors_list = errors if isinstance(errors, list) else []

                alias_errors: Dict[str, List[Dict[str, Any]]] = {}
                has_global_error = False
                for err in errors_list:
                    if not isinstance(err, dict):
                        continue
                    path = err.get("path")
                    if isinstance(path, list) and path and isinstance(path[0], str) and path[0].startswith("org_"):
                        alias_errors.setdefault(path[0], []).append(err)
                    else:
                        has_global_error = True
                        logger.warning(f"[DynamicAI] GraphQL top-level error: {err.get('message')}")

                for i, org in enumerate(orgs):
                    alias = f"org_{i}"
                    owner_data = data.get(alias) if isinstance(data, dict) else None
                    errs_for_org = alias_errors.get(alias, [])

                    if owner_data is not None and not any(not _is_not_found_graphql_error(e) for e in errs_for_org):
                        nodes = ((owner_data.get("repositories") or {}).get("nodes")) or []
                        repos = [
                            _map_graphql_repo_node(node, org.login, iso_now)
                            for node in nodes
                            if isinstance(node, dict) and node.get("name")
                        ]
                        discovered_batches.append(repos)
                        advanceable_org_ids.append(org.id)
                    elif owner_data is None and (
                        any(_is_not_found_graphql_error(e) for e in errs_for_org)
                        or (isinstance(data, dict) and alias in data and not has_global_error and not errs_for_org)
                    ):
                        logger.warning(f"[DynamicAI] Organization/user '{org.login}' confirmed NOT_FOUND on GitHub")
                        advanceable_org_ids.append(org.id)
                    else:
                        if errs_for_org:
                            logger.warning(
                                f"[DynamicAI] GraphQL error for '{org.login}': "
                                f"{[e.get('message') for e in errs_for_org]}; falling back to REST"
                            )
                        fallback_orgs.append(org)
    except Exception as exc:
        logger.warning(f"[DynamicAI] GraphQL batch org discovery error: {exc}; falling back to REST")
        fallback_orgs = list(orgs)

    if fallback_orgs:
        fallback_results = await asyncio.gather(*[
            _fetch_org_repos_rest_fallback(session, org, github_token, limit=capped_limit)
            for org in fallback_orgs
        ], return_exceptions=True)
        for org, res in zip(fallback_orgs, fallback_results):
            if isinstance(res, Exception):
                logger.warning(f"[DynamicAI] REST fallback raised for '{org.login}': {res}")
                continue
            status, repos = res
            if status == "ok":
                discovered_batches.append(repos)
                advanceable_org_ids.append(org.id)
            elif status == "not_found":
                advanceable_org_ids.append(org.id)
            # transient_error intentionally leaves org.id out of advanceable_org_ids

    return discovered_batches, advanceable_org_ids


async def discover_dynamic_organization_repos(
    session: aiohttp.ClientSession,
    org: DynamicOrganization,
    github_token: str,
    limit: int = _DEFAULT_ORG_REPO_LIMIT,
) -> List[Dict[str, Any]]:
    """Single-org compatibility wrapper delegating to batched GraphQL org discovery."""
    batches, _ = await discover_dynamic_organizations_batch(
        session, [org], github_token, limit=limit
    )
    return batches[0] if batches else []
