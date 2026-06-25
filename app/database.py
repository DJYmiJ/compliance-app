"""SQLAlchemy database setup (SQLite by default, swappable to MySQL/Postgres).

To switch databases later, change SQLALCHEMY_URL only -- e.g.:
    mysql+pymysql://user:pass@localhost/compliance
    postgresql+psycopg://user:pass@localhost/compliance
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from .config import DB_PATH, UPLOAD_DIR, IMPORT_DIR

# SQLite connection string. `check_same_thread=False` is required so FastAPI's
# threadpool can share the connection.
SQLALCHEMY_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(SQLALCHEMY_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

# Ensure the upload/import directories exist.
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
IMPORT_DIR.mkdir(parents=True, exist_ok=True)


def get_db():
    """FastAPI dependency: yields a DB session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create all tables (idempotent). Called once on app startup."""
    from . import dbmodels  # noqa: F401  (ensures models are registered)
    Base.metadata.create_all(bind=engine)
    _migrate(dbmodels)


def _migrate(dbmodels):
    """Add columns introduced after initial schema via ALTER TABLE.

    SQLite supports ADD COLUMN natively. This is idempotent — it checks
    existing columns before altering.
    """
    from sqlalchemy import inspect, text

    insp = inspect(engine)

    # standard_tests: add procedure, equipment, pass_criteria if missing
    if "standard_tests" in insp.get_table_names():
        existing = {c["name"] for c in insp.get_columns("standard_tests")}
        with engine.begin() as conn:
            if "procedure" not in existing:
                conn.execute(text("ALTER TABLE standard_tests ADD COLUMN procedure TEXT DEFAULT ''"))
            if "equipment" not in existing:
                conn.execute(text("ALTER TABLE standard_tests ADD COLUMN equipment TEXT DEFAULT ''"))
            if "pass_criteria" not in existing:
                conn.execute(text("ALTER TABLE standard_tests ADD COLUMN pass_criteria TEXT DEFAULT ''"))

    # projects: add meta_json, status if missing
    if "projects" in insp.get_table_names():
        existing = {c["name"] for c in insp.get_columns("projects")}
        with engine.begin() as conn:
            if "meta_json" not in existing:
                conn.execute(text("ALTER TABLE projects ADD COLUMN meta_json TEXT DEFAULT '{}'"))
            if "status" not in existing:
                conn.execute(text("ALTER TABLE projects ADD COLUMN status TEXT DEFAULT 'draft'"))

    # standards: add red_article, date_of_effect, date_of_withdrawal, replaced_by if missing
    if "standards" in insp.get_table_names():
        existing = {c["name"] for c in insp.get_columns("standards")}
        with engine.begin() as conn:
            if "red_article" not in existing:
                conn.execute(text("ALTER TABLE standards ADD COLUMN red_article TEXT"))
            if "date_of_effect" not in existing:
                conn.execute(text("ALTER TABLE standards ADD COLUMN date_of_effect TEXT"))
            if "date_of_withdrawal" not in existing:
                conn.execute(text("ALTER TABLE standards ADD COLUMN date_of_withdrawal TEXT"))
            if "replaced_by" not in existing:
                conn.execute(text("ALTER TABLE standards ADD COLUMN replaced_by TEXT"))
