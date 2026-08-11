from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker


class DBConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str


db_config = DBConfig()

print(db_config.DATABASE_URL)

Base = declarative_base()

engine = create_engine(db_config.DATABASE_URL, pool_pre_ping=True)

Session = sessionmaker(bind=engine)


def get_db():
    session = Session()
    try:
        yield session
    finally:
        session.close()
