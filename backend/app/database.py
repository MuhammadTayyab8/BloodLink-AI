"""Database connection + small automatic migrations.

SQLite locally, PostgreSQL (e.g. Neon) in production: set DATABASE_URL.
"""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL, NOTIFY_CHANNELS
from app.models import Base, SystemSettings

if DATABASE_URL.startswith("sqlite"):
    # SQLite needs this because the monitor and agents run in other threads
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    """FastAPI dependency: one session per HTTP request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after the first version. `create_all` creates new tables but
# never adds columns to existing ones, so we add missing (nullable) columns here.
_NEW_COLUMNS = {
    "blood_requests": {
        "requester_phone": "VARCHAR", "notes": "VARCHAR", "source": "VARCHAR", "slip_summary": "VARCHAR",
        "needed_by": "TIMESTAMP", "fulfilled_at": "TIMESTAMP", "escalated_at": "TIMESTAMP",
        "screening_verdict": "VARCHAR", "screening_reason": "VARCHAR", "next_review_at": "TIMESTAMP",
    },
    "outreach_waves": {"reason": "VARCHAR"},
    "donor_outreaches": {
        "available_at": "TIMESTAMP", "note": "VARCHAR",
        "verification_sent_at": "TIMESTAMP", "verification_status": "VARCHAR",
    },
    "ai_logs": {"model": "VARCHAR"},
}


def _migrate():
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in _NEW_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, sql_type in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}"))
                    print(f"[migration] added {table}.{name}")
        # requester_email became optional (WhatsApp requests may have only a phone)
        if engine.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE blood_requests ALTER COLUMN requester_email DROP NOT NULL"))


def init_db():
    Base.metadata.create_all(bind=engine)
    _migrate()
    db = SessionLocal()
    try:
        if not db.query(SystemSettings).first():
            channels = ",".join(c.capitalize().replace("Whatsapp", "WhatsApp") for c in NOTIFY_CHANNELS)
            db.add(SystemSettings(preferred_channels=channels or "Email"))
            db.commit()
    finally:
        db.close()


def reset_database():
    """Drop and recreate every table (used by scripts/reset_db.py)."""
    Base.metadata.drop_all(bind=engine)
    init_db()
