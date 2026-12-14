# Repodar — Entity Relationship Diagram (ERD)

Generated strictly from SQLAlchemy models in `backend/app/models/` and Alembic migrations in `backend/alembic/versions/`.

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    repositories ||--o{ daily_metrics : "has"
    repositories ||--o{ computed_metrics : "has"
    repositories ||--o{ trend_alerts : "triggers"
    repositories ||--o{ watchlist_items : "watched_by"
    repositories ||--o{ repo_contributors : "has"
    repositories ||--o{ fork_snapshots : "forked_to"
    repositories ||--o{ repo_releases : "publishes"
    repositories ||--o{ social_mentions : "mentioned_in"

    trend_alerts ||--o{ alert_notifications : "delivers"
    collections ||--o{ collection_votes : "receives"
    a2a_services ||--o{ a2a_capabilities : "exposes"

    research_sessions ||--o{ research_messages : "contains"
    research_sessions ||--o{ research_pins : "pins"
    research_sessions ||--o| research_reports : "generates"
    research_sessions ||--o| research_shares : "shared_via"

    repositories {
        varchar36 id PK
        varchar255 owner
        varchar255 name
        varchar100 category
        integer stars_snapshot
        boolean is_active
        varchar50 source
    }
    daily_metrics {
        varchar36 id PK
        varchar36 repo_id FK
        datetime captured_at
        integer stars
        integer forks
        integer open_issues
        integer closed_issues
        json language_breakdown
    }
    computed_metrics {
        varchar36 id PK
        varchar36 repo_id FK
        date date
        float trend_score
        float sustainability_score
        varchar10 sustainability_label
    }
    trend_alerts {
        varchar36 id PK
        varchar36 repo_id FK
        varchar50 alert_type
        datetime triggered_at
        boolean is_read
    }
    alert_notifications {
        varchar36 id PK
        varchar36 alert_id FK
        varchar255 destination_email
        varchar24 status
    }
    watchlist_items {
        varchar36 id PK
        varchar128 user_id
        varchar36 repo_id FK
        float alert_threshold
    }
    repo_contributors {
        varchar36 id PK
        varchar36 repo_id FK
        varchar255 login
        integer contributions
    }
    fork_snapshots {
        varchar36 id PK
        varchar36 parent_repo_id FK
        varchar512 fork_full_name
        date snapshot_date
    }
    repo_releases {
        varchar36 id PK
        varchar36 repo_id FK
        varchar128 tag_name
        datetime published_at
    }
    social_mentions {
        varchar36 id PK
        varchar36 repo_id FK
        varchar32 platform
        varchar512 post_url
    }
    collections {
        varchar36 id PK
        varchar200 title
        varchar100 share_slug UK
        varchar255 created_by
    }
    collection_votes {
        varchar36 id PK
        varchar36 collection_id FK
        varchar255 user_id
        integer direction
    }
    a2a_services {
        varchar36 id PK
        varchar512 base_url UK
        varchar32 status
    }
    a2a_capabilities {
        varchar36 id PK
        varchar36 service_id FK
        varchar255 name
    }
    research_sessions {
        varchar36 id PK
        varchar255 user_id
        varchar255 title
    }
    research_messages {
        varchar36 id PK
        varchar36 session_id FK
        varchar10 role
    }
    research_pins {
        varchar36 id PK
        varchar36 session_id FK
        varchar512 repo_full_name
    }
    research_reports {
        varchar36 id PK
        varchar36 session_id FK
    }
    research_shares {
        varchar36 id PK
        varchar36 session_id FK
        varchar64 token UK
    }
```

Standalone tables (no SQL FK constraint): `category_metrics_daily`, `alert_rules` (`repo_id` nullable logical ref), `api_keys`, `dynamic_organizations`, `ecosystem_reports`, `saved_filter_presets`, `subscribers`, `user_onboarding`, `weekly_snapshots`.

---

## 2. Table-by-Table Reference

### Core Repository & Metrics Tables

#### `repositories`
- **PK:** `id` (`VARCHAR(36)`)
- **Columns:** `name` (`VARCHAR(255)`), `owner` (`VARCHAR(255)`), `category` (`VARCHAR(100)`), `description` (`TEXT`, null), `github_url` (`VARCHAR(512)`), `primary_language` (`VARCHAR(100)`, null), `created_at` (`DATETIME`), `github_created_at` (`DATETIME`, null), `age_days` (`INTEGER`), `last_fetched_at` (`DATETIME`, null), `is_active` (`BOOLEAN`), `is_archived` (`BOOLEAN`), `source` (`VARCHAR(50)`), `discovered_at` (`DATETIME`, null), `last_seen_trending` (`DATETIME`, null), `topics` (`JSON` / `JSONB` in PG, null), `tech_stack_json` (`JSON`, null), `dependencies_json` (`JSON`, null), `categories` (`JSON`, null), `ecosystem_data_json` (`JSON`, null), `license_category` (`VARCHAR(50)`, null), `has_ci_cd` (`BOOLEAN`), `has_tests` (`BOOLEAN`), `stars_snapshot` (`INTEGER`), `repo_summary` (`TEXT`, null), `repo_summary_generated_at` (`DATETIME`, null), `commit_activity_json` (`TEXT`, null), `commit_activity_updated_at` (`DATETIME`, null).
- **Indexes:** `ix_repositories_id`, `ix_repositories_owner_name` (`owner`, `name`), `ix_repositories_category`, `ix_repositories_primary_language` *(via model/migrations)*, `ix_repositories_is_active`, `ix_repositories_is_archived`, `ix_repositories_source_active` (`source`, `is_active`), `ix_repositories_stars_snapshot`, `ix_repositories_active_stars` (`is_active`, `stars_snapshot`), `ix_repositories_last_fetched_at`, `ix_repositories_categories_gin`, `idx_repo_topics_gin` (GIN on `topics` in PG).

#### `daily_metrics`
- **PK:** `id` (`VARCHAR(36)`) · **FK:** `repo_id` → `repositories.id`
- **Columns:** `captured_at` (`DATETIME`), `stars`, `forks`, `watchers`, `contributors`, `open_issues` (`INTEGER`), `closed_issues` (`INTEGER`, null), `open_prs`, `merged_prs`, `releases`, `commit_count`, `daily_commit_delta`, `daily_star_delta`, `daily_fork_delta`, `daily_pr_delta` (`INTEGER`), `language_breakdown` (`JSON` / `JSONB` in PG, null).
- **Indexes:** `ix_daily_metrics_repo_id`, `ix_daily_metrics_captured_at`, `ix_daily_metrics_repo_date` (`repo_id`, `captured_at`), `idx_dm_lang_breakdown_gin` (GIN on `language_breakdown` in PG).

#### `computed_metrics`
- **PK:** `id` (`VARCHAR(36)`) · **FK:** `repo_id` → `repositories.id`
- **Columns:** `date` (`DATE`), `computed_at` (`DATETIME`), `star_velocity_7d`, `star_velocity_30d`, `acceleration`, `contributor_growth_rate`, `fork_to_star_ratio`, `issue_close_rate`, `release_frequency`, `trend_score`, `sustainability_score` (`FLOAT`), `sustainability_label` (`VARCHAR(10)`), `explanation` (`TEXT`, null).
- **Indexes:** `ix_computed_metrics_repo_id`, `ix_computed_metrics_date`, `ix_computed_metrics_computed_at`, `ix_computed_metrics_repo_date` (`repo_id`, `date`), `ix_computed_metrics_date_trend` (`date`, `trend_score`), `ix_computed_metrics_date_sust` (`date`, `sustainability_score`), `ix_computed_metrics_date_vel7` (`date`, `star_velocity_7d`), `ix_computed_metrics_date_vel30` (`date`, `star_velocity_30d`), `ix_computed_metrics_date_accel` (`date`, `acceleration`, `star_velocity_7d`, `trend_score`).

#### `category_metrics_daily`
- **PK:** `id` (`VARCHAR(36)`)
- **Columns:** `date` (`DATE`), `category` (`VARCHAR(100)`), `period_days`, `total_stars`, `total_contributors`, `total_merged_prs`, `repo_count`, `period_star_gain`, `period_pr_gain` (`INTEGER`), `avg_open_prs`, `weekly_velocity`, `mom_growth_pct`, `trend_composite` (`FLOAT`), `computed_at` (`DATETIME`).
- **Indexes:** `ix_category_metrics_daily_date`, `ix_category_metrics_daily_category`, `ix_category_metrics_date_period` (`date`, `period_days`), `ix_category_metrics_daily_computed_at`.

### Enrichment, Alerts & Ecosystem Tables

| Table | PK | FKs | Key Columns | Indexes |
| --- | --- | --- | --- | --- |
| `trend_alerts` | `id` (`VARCHAR(36)`) | `repo_id` → `repositories.id` | `alert_type`, `window_days`, `headline`, `metric_value`, `threshold`, `baseline_mean`, `baseline_stddev`, `z_score`, `percentile`, `is_sustained`, `momentum_direction`, `triggered_at`, `is_read`, `extra_json` | `ix_trend_alerts_repo_id`, `ix_trend_alerts_alert_type`, `ix_trend_alerts_triggered_read` (`triggered_at`, `is_read`) |
| `alert_notifications` | `id` (`VARCHAR(36)`) | `alert_id` → `trend_alerts.id` | `user_id`, `destination_email`, `channel`, `status`, `error_message`, `sent_at` | `ix_alert_notifications_alert_id`, `ix_alert_notifications_user_id`, `ix_alert_notifications_destination_email` |
| `alert_rules` | `id` (`VARCHAR(36)`) | — (`repo_id` nullable) | `user_id`, `repo_id`, `condition`, `name`, `frequency`, `webhook_url`, `channels`, `is_active`, `created_at`, `updated_at`, `last_fired_at` | `ix_alert_rules_user_id`, `ix_alert_rules_repo_id`, `ix_alert_rules_active` |
| `repo_contributors` | `id` (`VARCHAR(36)`) | `repo_id` → `repositories.id` | `login`, `avatar_url`, `contributions`, `updated_at` | `ix_repo_contributors_repo_id`, `ix_repo_contributors_login` |
| `fork_snapshots` | `id` (`VARCHAR(36)`) | `parent_repo_id` → `repositories.id` | `fork_owner`, `fork_name`, `fork_full_name`, `github_url`, `stars`, `forks`, `open_issues`, `primary_language`, `last_push_at`, `is_diverged`, `snapshot_date`, `captured_at` | `ix_fork_snapshots_parent_repo_id`, `ix_fork_snapshots_snapshot_date` |
| `repo_releases` | `id` (`VARCHAR(36)`) | `repo_id` → `repositories.id` | `tag_name`, `name`, `body_truncated`, `published_at`, `is_prerelease`, `html_url`, `fetched_at` | `ix_repo_releases_repo_id`, `ix_repo_releases_repo_published` (`repo_id`, `published_at`) |
| `social_mentions` | `id` (`VARCHAR(36)`) | `repo_id` → `repositories.id` | `platform`, `post_title`, `post_url`, `upvotes`, `comment_count`, `subreddit`, `posted_at`, `fetched_at` | `ix_social_mentions_repo_id`, `ix_social_mentions_repo_platform` (`repo_id`, `platform`) |
| `dynamic_organizations` | `id` (`VARCHAR(36)`) | — | `login` (UK), `name`, `primary_technology`, `technologies` (`JSON`), `repo_count`, `total_stars`, `source`, `is_active`, `delta_status`, `last_synced_at`, `created_at`, `updated_at`, `signal_metadata` (`JSON`) | `ix_dynamic_organizations_login` (UK), `ix_dynamic_organizations_is_active`, `ix_dynamic_organizations_delta_status`, `ix_dynamic_orgs_active_synced` |
| `ecosystem_reports` | `id` (`VARCHAR(36)`) | — | `period_type`, `period_label`, `generated_at`, `report_json` | `ix_ecosystem_reports_period_type`, `ix_ecosystem_reports_generated_at` |
| `weekly_snapshots` | `id` (`VARCHAR(36)`) | — | `week_id` (`VARCHAR(16)`, UK), `published_at`, `data_json` | `ix_weekly_snapshots_week_id` (UK) |

### User, Auth, API & Unmounted Model Tables

| Table | PK | FKs | Key Columns | Indexes |
| --- | --- | --- | --- | --- |
| `watchlist_items` | `id` (`VARCHAR(36)`) | `repo_id` → `repositories.id` | `user_id`, `created_at`, `alert_threshold`, `notify_email`, `notify_webhook` | `ix_watchlist_items_user_id`, `ix_watchlist_items_repo_id` |
| `api_keys` | `id` (`VARCHAR(36)`) | — | `key_hash` (`VARCHAR(64)`, UK), `user_id`, `name`, `tier`, `calls_today`, `calls_this_month`, `calls_total`, `calls_day_reset_at`, `created_at`, `last_used_at`, `is_active` | `ix_api_keys_key_hash` (UK), `ix_api_keys_user_id` |
| `subscribers` | `id` (`VARCHAR(36)`) | — | `user_id` (UK), `email` (UK), `verticals_json`, `email_frequency`, `is_confirmed`, `confirm_token` (UK), `unsubscribe_token` (UK), `created_at`, `confirmed_at`, `last_digest_sent_at` | `ix_subscribers_user_id` (UK), `ix_subscribers_email` (UK) |
| `user_onboarding` | `id` (`VARCHAR(36)`) | — | `user_id` (UK), `selected_verticals_json`, `current_step`, `interests_completed`, `watchlist_completed`, `alerts_completed`, `tour_completed`, `onboarding_completed`, `created_at`, `updated_at`, `completed_at`, `skipped_at` | `ix_user_onboarding_user_id` (UK) |
| `saved_filter_presets` | `id` (`VARCHAR(36)`) | — | `user_id`, `name`, `filter_json`, `created_at`, `updated_at` | `ix_saved_filter_presets_user_id` |
| `collections` | `id` (`VARCHAR(36)`) | — | `title`, `description`, `repo_ids_json`, `votes`, `is_public`, `created_by`, `created_at`, `updated_at`, `share_slug` (UK) | `ix_collections_votes`, `ix_collections_created_by` |
| `collection_votes` | `id` (`VARCHAR(36)`) | `collection_id` → `collections.id` | `user_id`, `direction`, `voted_at` | `ix_collection_votes_collection_id` |
| `a2a_services` | `id` (`VARCHAR(36)`) | — | `name`, `provider`, `base_url` (UK), `description`, `version`, `categories`, `status`, `response_latency_ms`, `auth_schemes`, `input_modes`, `output_modes`, `documentation_url`, `supports_streaming`, `created_at`, `last_checked_at`, `last_seen_at` | `ix_a2a_services_id`, `ix_a2a_services_base_url` (UK), `ix_a2a_services_status`, `ix_a2a_services_status_last_seen` |
| `a2a_capabilities` | `id` (`VARCHAR(36)`) | `service_id` → `a2a_services.id` | `name`, `method`, `path`, `description` | `ix_a2a_capabilities_id`, `ix_a2a_capabilities_service_id` |
| `research_sessions` | `id` (`VARCHAR(36)`) | — | `user_id`, `title`, `description`, `verticals_json`, `intent_profile`, `created_at`, `updated_at` | `ix_research_sessions_user_id`, `ix_research_sessions_created_at`, `ix_research_sessions_user_updated` |
| `research_messages` | `id` (`VARCHAR(36)`) | `session_id` → `research_sessions.id` | `role`, `content`, `intent`, `github_query`, `query_explanation`, `repos_json`, `confidence`, `created_at` | `ix_research_messages_session_id`, `ix_research_messages_created_at` |
| `research_pins` | `id` (`VARCHAR(36)`) | `session_id` → `research_sessions.id` | `repo_full_name`, `repo_data_json`, `note`, `stage`, `pinned_at` | `ix_research_pins_session_id`, `ix_research_pins_session_repo` (UK) |
| `research_reports` | `id` (`VARCHAR(36)`) | `session_id` → `research_sessions.id` | `content_md`, `repos_count`, `queries_json`, `generated_at` | `ix_research_reports_session_id` (UK) |
| `research_shares` | `id` (`VARCHAR(36)`) | `session_id` → `research_sessions.id` | `token` (UK), `expires_at`, `created_at` | `ix_research_shares_session_id` (UK), `ix_research_shares_token` (UK) |

---

## 3. Materialized Views (PostgreSQL)

Created in Alembic migration `f6e8ab0e36a7_create_materialized_views.py` and refreshed concurrently in Phase 10 of `_run_pipeline_sync` (`backend/app/main.py`). SQLite local environments receive simplified `VIEW` stubs.

| View | Unique Index | Columns | Source |
| --- | --- | --- | --- |
| `mv_language_radar` | `idx_mv_language_radar_lang (language)` | `language`, `repo_count`, `total_stars`, `avg_trend_score`, `avg_sustainability_score`, `weekly_star_velocity`, `top_repo`, `categories` | `repositories` + latest `computed_metrics` + latest `daily_metrics.language_breakdown` (`jsonb_object_keys`) |
| `mv_topic_momentum` | `idx_mv_topic_momentum_topic (topic)` | `topic`, `repo_count`, `avg_trend_score`, `total_star_velocity`, `avg_acceleration`, `top_repos` (top 5 JSONB array) | `repositories.topics` (`jsonb_array_elements_text`) + latest `computed_metrics` |
| `mv_leaderboard` | `idx_mv_leaderboard_repo (repo_id)` | `rank`, `repo_id`, `owner`, `name`, `category`, `github_url`, `primary_language`, `age_days`, `current_stars`, `trend_score`, `acceleration`, `star_velocity_7d`, `sustainability_score`, `sustainability_label` | `repositories` + latest `computed_metrics` |
| `mv_org_health` | `idx_mv_org_health_org (org)` | `org`, `repo_count`, `total_stars`, `total_forks`, `total_open_issues`, `total_contributors`, `avg_sustainability_score`, `avg_trend_score`, `green_repos`, `yellow_repos`, `red_repos` | `repositories` grouped by `owner` + latest `computed_metrics` + latest `daily_metrics` |
