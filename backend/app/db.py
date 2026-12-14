from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings

options = {}
if settings.database_url.startswith("sqlite"):
    options["connect_args"] = {"check_same_thread": False}
elif settings.production:
    options.update(
        connect_args={"connect_timeout": 15},
        pool_pre_ping=True,
        pool_size=4,
        max_overflow=2,
        pool_timeout=15,
        hide_parameters=True,
    )
engine = create_engine(settings.database_url, **options)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

class Base(DeclarativeBase): pass

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()
