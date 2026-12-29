import os
import sys
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# On Railway (production), DATABASE_URL must be PostgreSQL (auto-injected by plugin)
# Locally, default to SQLite for development
if not DATABASE_URL:
    # Check if we're likely on Railway (has RAILWAY_ENVIRONMENT set)
    if os.getenv("RAILWAY_ENVIRONMENT"):
        raise ValueError(
            "FATAL: DATABASE_URL not set on Railway. "
            "Add PostgreSQL plugin to Railway dashboard. "
            "It will auto-inject DATABASE_URL as a PostgreSQL connection string."
        )
    # Local development default
    DATABASE_URL = "sqlite:///./repodar.db"

# Normalize Railway/Heroku-style postgres:// → postgresql:// (SQLAlchemy 2.x requires this)
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# Validate database type
if not (DATABASE_URL.startswith("sqlite") or DATABASE_URL.startswith("postgresql")):
    raise ValueError(
        f"Unsupported DATABASE_URL. Must be SQLite (local) or PostgreSQL (production). Got: {DATABASE_URL}"
    )

# Configure engine based on database type
connect_args = {}
engine_kwargs = {"echo": False}

if DATABASE_URL.startswith("sqlite"):
    # SQLite: Local development only
    connect_args = {"check_same_thread": False}
    engine = create_engine(DATABASE_URL, connect_args=connect_args, **engine_kwargs)
    pipeline_engine = engine
    
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            # WAL mode not supported on some file systems
            # Fall back to DELETE mode (more compatible but slower)
            try:
                cursor.execute("PRAGMA journal_mode=DELETE")
                cursor.execute("PRAGMA synchronous=FULL")
            except Exception:
                pass
        cursor.close()

elif DATABASE_URL.startswith("postgresql"):  # includes normalized postgres:// URLs
    # PostgreSQL: Production on Railway / Neon
    # Optimized connection pooling for background pipeline workloads
    pool_size = int(os.getenv("DB_POOL_SIZE", "5"))
    max_overflow = int(os.getenv("DB_MAX_OVERFLOW", "5"))
    pool_timeout = int(os.getenv("DB_POOL_TIMEOUT", "5"))
    statement_timeout_ms = int(os.getenv("DB_STATEMENT_TIMEOUT_MS", "15000"))
    lock_timeout_ms = int(os.getenv("DB_LOCK_TIMEOUT_MS", "5000"))
    pg_connect_args = {"connect_timeout": 10, "keepalives": 1, "keepalives_idle": 30}
    pg_options = []
    if statement_timeout_ms > 0:
        pg_options.append(f"-c statement_timeout={statement_timeout_ms}")
    if lock_timeout_ms > 0:
        pg_options.append(f"-c lock_timeout={lock_timeout_ms}")
    if pg_options:
        pg_connect_args["options"] = " ".join(pg_options)

    engine_kwargs.update({
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_pre_ping": True,    # Test connections before using
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),     # Recycle connections every 30 minutes
        "pool_timeout": pool_timeout,
        "connect_args": pg_connect_args,
    })
    engine = create_engine(DATABASE_URL, **engine_kwargs)

    # Separate engine for long-running background pipeline, seed, cleanup & admin jobs
    # (no short API statement_timeout / lock_timeout; persists across commits).
    pipeline_engine_kwargs = {
        "echo": False,
        "pool_size": int(os.getenv("DB_PIPELINE_POOL_SIZE", "2")),
        "max_overflow": int(os.getenv("DB_PIPELINE_MAX_OVERFLOW", "2")),
        "pool_pre_ping": True,
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),
        "pool_timeout": int(os.getenv("DB_PIPELINE_POOL_TIMEOUT", "30")),
        "connect_args": {
            "connect_timeout": 10,
            "keepalives": 1,
            "keepalives_idle": 30,
            "options": "-c statement_timeout=0 -c lock_timeout=0",
        },
    }
    pipeline_engine = create_engine(DATABASE_URL, **pipeline_engine_kwargs)
    
    # Set application name for monitoring and debugging
    @event.listens_for(engine, "connect")
    def set_application_name(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SET application_name = 'repodar-api'")
        except Exception:
            pass  # Not critical if fails
        cursor.close()

else:
    # Fallback to sqlite if somehow it doesn't match above patterns
    engine = create_engine(DATABASE_URL, **engine_kwargs)
    pipeline_engine = engine

import time
import threading
import logging

pool_logger = logging.getLogger("app.database.pool")
_active_connections_lock = threading.Lock()
_active_connections = {}

def _check_pool_exhaustion(t_now):
    pool = engine.pool
    pool_size = 0
    if hasattr(pool, "size"):
        try:
            pool_size = pool.size()
        except Exception:
            pass
    if pool_size <= 0:
        pool_size = getattr(pool, "_pool_size", 2)
        
    checked_out = len(_active_connections)
    
    longest_checkout = 0.0
    with _active_connections_lock:
        for conn_id, info in _active_connections.items():
            duration = t_now - info["checkout_time"]
            if duration > longest_checkout:
                longest_checkout = duration
            
    overflow = 0
    if hasattr(pool, "overflow"):
        try:
            overflow = pool.overflow()
        except Exception:
            pass
            
    is_postgresql = engine.dialect.name == "postgresql"
    pool_exhausted = is_postgresql and pool_size > 0 and checked_out >= pool_size
    long_checkout = longest_checkout > 10.0
    
    if pool_exhausted or long_checkout:
        pool_logger.warning(
            f"[POOL WARNING]\n"
            f"Checked Out: {checked_out}/{pool_size}\n"
            f"Overflow: {overflow}\n"
            f"Longest Checkout: {longest_checkout:.1f}s"
        )

@event.listens_for(engine, "checkout")
def receive_checkout(dbapi_connection, connection_record, connection_proxy):
    t_now = time.time()
    connection_record.info['checkout_time'] = t_now
    conn_id = id(dbapi_connection)
    with _active_connections_lock:
        _active_connections[conn_id] = {
            "checkout_time": t_now,
            "thread_name": threading.current_thread().name,
        }
    _check_pool_exhaustion(t_now)

@event.listens_for(engine, "checkin")
def receive_checkin(dbapi_connection, connection_record):
    t_now = time.time()
    conn_id = id(dbapi_connection)
    with _active_connections_lock:
        _active_connections.pop(conn_id, None)
        
    checkout_time = connection_record.info.get('checkout_time')
    if checkout_time:
        duration = t_now - checkout_time
        if duration > 10.0:
            pool_logger.warning(
                f"[POOL WARNING] Connection {conn_id} checked in after being held for {duration:.1f}s"
            )
        elif duration > 5.0:
            pool_logger.warning(
                f"SQLAlchemy connection {conn_id} held for {duration:.2f} seconds! "
                "This could indicate a session/transaction leak or network boundary call."
            )
    _check_pool_exhaustion(t_now)

_SLOW_QUERY_MS = float(os.getenv("DB_SLOW_QUERY_MS", "500"))


@event.listens_for(engine, "before_cursor_execute")
def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    conn.info.setdefault("_query_start_time", []).append(time.monotonic())


@event.listens_for(engine, "after_cursor_execute")
def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    start_stack = conn.info.get("_query_start_time")
    if not start_stack:
        return
    elapsed_ms = (time.monotonic() - start_stack.pop()) * 1000.0
    if elapsed_ms >= _SLOW_QUERY_MS:
        pool_logger.warning(
            "[SLOW QUERY] %.1fms | %s",
            elapsed_ms,
            " ".join(statement.split())[:300],
        )


@event.listens_for(engine, "handle_error")
def _handle_cursor_error(exception_context):
    conn = exception_context.connection
    elapsed_ms = None
    if conn is not None:
        start_stack = conn.info.get("_query_start_time")
        if start_stack:
            elapsed_ms = (time.monotonic() - start_stack.pop()) * 1000.0
    stmt = " ".join((exception_context.statement or "").split())[:300]
    err = exception_context.original_exception or exception_context.sqlalchemy_exception
    if elapsed_ms is not None:
        pool_logger.warning("[QUERY ERROR] %.1fms | %s | %s", elapsed_ms, type(err).__name__, stmt)
    else:
        pool_logger.warning("[QUERY ERROR] %s | %s", type(err).__name__, stmt)


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
PipelineSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=pipeline_engine)

Base = declarative_base()


def get_db():
    """FastAPI dependency that yields a DB session and ensures cleanup with safe rollback on error."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        try:
            db.rollback()
        except Exception as rb_err:
            logging.getLogger("app.database").warning(f"Session rollback failed during exception unwind: {rb_err}")
        raise
    finally:
        db.close()


def ensure_db_schema_upgraded(db_engine):
    """
    Checks if required columns exist in database tables and adds them dynamically if missing.
    Ensures backward compatibility and auto-migration in both SQLite and PostgreSQL.
    """
    from sqlalchemy import inspect, text
    import logging
    db_logger = logging.getLogger("app.database.migration")
    inspector = inspect(db_engine)
    
    # Check if tables exist before running checks (Base.metadata.create_all must run first)
    if not inspector.has_table("research_sessions") or not inspector.has_table("repositories"):
        return
        
    is_postgres = db_engine.dialect.name == "postgresql"
    default_bool = "FALSE" if is_postgres else "0"
    json_type = "JSONB" if is_postgres else "TEXT"

    with db_engine.begin() as conn:
        if is_postgres:
            conn.execute(text("SET LOCAL statement_timeout = 0"))
            conn.execute(text("SET LOCAL lock_timeout = 0"))
        # 1. Upgrade research_sessions
        session_cols = {c["name"] for c in inspector.get_columns("research_sessions")}
        if "intent_profile" not in session_cols:
            db_logger.info("Auto-migrating: Adding column 'intent_profile' to 'research_sessions'")
            conn.execute(text("ALTER TABLE research_sessions ADD COLUMN intent_profile VARCHAR(50) NOT NULL DEFAULT 'developer'"))
            
        # 2. Upgrade repositories
        repo_cols = {c["name"] for c in inspector.get_columns("repositories")}
        if "tech_stack_json" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'tech_stack_json' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN tech_stack_json {json_type}"))
            
        if "dependencies_json" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'dependencies_json' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN dependencies_json {json_type}"))

        if "categories" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'categories' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN categories {json_type}"))

        if "ecosystem_data_json" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'ecosystem_data_json' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN ecosystem_data_json {json_type}"))
            
        if "license_category" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'license_category' to 'repositories'")
            conn.execute(text("ALTER TABLE repositories ADD COLUMN license_category VARCHAR(50) DEFAULT 'unknown'"))
            
        if "has_ci_cd" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'has_ci_cd' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN has_ci_cd BOOLEAN NOT NULL DEFAULT {default_bool}"))
            
        if "has_tests" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'has_tests' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN has_tests BOOLEAN NOT NULL DEFAULT {default_bool}"))

        if "is_archived" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'is_archived' to 'repositories'")
            conn.execute(text(f"ALTER TABLE repositories ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT {default_bool}"))

        if "github_created_at" not in repo_cols:
            db_logger.info("Auto-migrating: Adding column 'github_created_at' to 'repositories'")
            conn.execute(text("ALTER TABLE repositories ADD COLUMN github_created_at TIMESTAMP"))

        # 3. Ensure dynamic_organizations table
        if not inspector.has_table("dynamic_organizations"):
            from app.models.dynamic_organization import DynamicOrganization
            db_logger.info("Auto-migrating: Creating table 'dynamic_organizations'")
            DynamicOrganization.__table__.create(bind=conn, checkfirst=True)

        # 4. Ensure performance composite indexes exist (SQLite + Postgres safe, idempotent)
        perf_indexes = [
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
        for table_name, index_name, cols_sql in perf_indexes:
            if inspector.has_table(table_name):
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({cols_sql})"))


