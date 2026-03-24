"""
╔══════════════════════════════════════════════════════════════════════════════╗
║         MECCO — Warehouse Management System (WMS)                          ║
║         database.py — Engine, Session, Base & DB Dependency                ║
║                                                                              ║
║         Prepared by: Ismail Makame Ali                                      ║
║         Organization: Mwananchi Engineering & Contracting Company Ltd       ║
║         Ref: MECCO-WMS-001 | Date: 13 March 2026                           ║
╚══════════════════════════════════════════════════════════════════════════════╝

Responsibilities of this file:
  - Define the database connection URL
  - Create the SQLAlchemy engine and session factory
  - Declare the DeclarativeBase that all ORM models inherit from
  - Expose get_db() FastAPI dependency for session injection
  - Expose init_db() to create all tables on first run

How other files use this:
  models.py  → imports Base, engine, generate_uuid
  schemas.py → no direct dependency on this file
  routers/   → imports get_db as a Depends() argument

Swap DATABASE_URL to PostgreSQL / MySQL for production:
  postgresql+psycopg2://user:pass@host:5432/mecco_wms
  mysql+pymysql://user:pass@host:3306/mecco_wms
"""

# ──────────────────────────────────────────────────────────────────────────────
# IMPORTS
# ──────────────────────────────────────────────────────────────────────────────
import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session

# Use central settings for DATABASE_URL so we can switch to Neon/Postgres
from settings import settings


# ──────────────────────────────────────────────────────────────────────────────
# CONNECTION URL
# ──────────────────────────────────────────────────────────────────────────────
# Read database URL from settings (defaults to local SQLite)
DATABASE_URL = settings.DATABASE_URL
# SQLite is the default for development. For production, set DATABASE_URL
# to your Neon/Postgres URL, e.g. provided by the Neon dashboard.
# For production, replace with a real database URL and remove connect_args.

# DATABASE_URL = "postgresql+psycopg2://user:password@localhost:5432/mecco_wms"
# DATABASE_URL = "mysql+pymysql://user:password@localhost:3306/mecco_wms"


# ──────────────────────────────────────────────────────────────────────────────
# ENGINE
# ──────────────────────────────────────────────────────────────────────────────
# If using SQLite, include the check_same_thread connect arg. For other
# databases (Postgres/Neon) do not pass SQLite-specific connect_args.
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite:") else {}

engine = create_engine(
    DATABASE_URL,
    # Always pass a mapping for connect_args. Passing None can cause SQLAlchemy
    # internals to attempt to iterate a None value which leads to a
    # TypeError: 'NoneType' object is not iterable. Use the empty dict when
    # no special connect args are required (e.g. non-sqlite DBs).
    connect_args=connect_args,
    echo=False,
    pool_pre_ping=True,
)


# ──────────────────────────────────────────────────────────────────────────────
# SESSION FACTORY
# ──────────────────────────────────────────────────────────────────────────────
SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    # ↑ Never commit automatically — always commit explicitly in your service layer.
    autoflush=False,
    # ↑ Do not flush pending changes to the DB before every query automatically.
    #   Gives you full control over when writes hit the database.
)


# ──────────────────────────────────────────────────────────────────────────────
# DECLARATIVE BASE — all ORM models inherit from this
# ──────────────────────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    """
    Shared metadata registry for all MECCO WMS ORM models.
    Import this in models.py:
        from database import Base
    """
    pass


# ──────────────────────────────────────────────────────────────────────────────
# UUID HELPER — reusable primary key generator
# ──────────────────────────────────────────────────────────────────────────────
def generate_uuid() -> str:
    """
    Generate a random UUID string for use as a primary key default.

    Usage in models.py:
        id = Column(String, primary_key=True, default=generate_uuid)
    """
    return str(uuid.uuid4())


# ──────────────────────────────────────────────────────────────────────────────
# FASTAPI DEPENDENCY — get_db()
# ──────────────────────────────────────────────────────────────────────────────
def get_db():
    """
    Yield a database session for the duration of a single HTTP request,
    then close it automatically — even if an exception is raised.

    Usage in a FastAPI router:
        from database import get_db
        from sqlalchemy.orm import Session
        from fastapi import Depends

        @router.get("/items")
        def list_items(db: Session = Depends(get_db)):
            return db.query(Item).all()
    """
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ──────────────────────────────────────────────────────────────────────────────
# TABLE INITIALIZER — init_db()
# ──────────────────────────────────────────────────────────────────────────────
def init_db() -> None:
    """
    Create all database tables defined in models.py.

    Call this once at application startup (e.g. in main.py):

        from database import init_db
        from models import *          # ensure all models are imported first

        @app.on_event("startup")
        def on_startup():
            init_db()

    In production, prefer Alembic migrations over init_db() for
    safe schema changes without data loss:
        alembic init alembic
        alembic revision --autogenerate -m "initial schema"
        alembic upgrade head
    """
    # models.py must be imported BEFORE this call so SQLAlchemy's metadata
    # knows about all the tables. The wildcard import in main.py handles this.
    Base.metadata.create_all(bind=engine)
    print("✅  MECCO WMS — All database tables created successfully.")


# ──────────────────────────────────────────────────────────────────────────────
# STANDALONE ENTRY POINT
# ──────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    # Run directly to test the connection:  python databas    set DATABASE_URL=postgresql://neondb_owner:npg_rbgtUJ63IuDH@ep-rough-dawn-a45dikld-pooler.us-east-1.aws.neon.tech/mecco_database?sslmode=require&channel_binding=requiree.py
    print("🔧  Testing database connection …")
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    print(f"✅  Connected successfully to: {DATABASE_URL}")