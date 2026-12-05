
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker


PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Load base configuration before reading APP_ENV. Otherwise an APP_ENV value
# defined only in .env is ignored and test mode may silently remain production.
load_dotenv(PROJECT_ROOT / ".env")

# Explicitly select the environment after loading base configuration.
APP_ENV = os.getenv("APP_ENV", "production").strip().lower()

# In test mode, override DATABASE_URL with isolated test config.
if APP_ENV == "test":
    test_env_file = PROJECT_ROOT / ".env.test"

    if not test_env_file.exists():
        raise RuntimeError(".env.test file not found")

    load_dotenv(test_env_file, override=True)


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/pharma_supply_chain",
)

# Safety guard: test mode must never connect to production DB.
if APP_ENV == "test":
    selected_database = make_url(DATABASE_URL).database

    if selected_database != "pharma_supply_chain_e2e_test":
        raise RuntimeError(
            "Safety check failed: test mode must use "
            "pharma_supply_chain_e2e_test"
        )


class Base(DeclarativeBase):
    pass


engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


def create_database_tables():
    from backend.database import models

    Base.metadata.create_all(bind=engine)
