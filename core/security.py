from datetime import datetime, timedelta, timezone
from passlib.context import CryptContext
from jose import jwt
from pydantic_settings import BaseSettings, SettingsConfigDict


class JWTConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60


jwt_config = JWTConfig()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def generate_access_token(user_id: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=jwt_config.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "exp": expire}
    return jwt.encode(payload, jwt_config.JWT_SECRET, algorithm=jwt_config.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, jwt_config.JWT_SECRET, algorithms=[jwt_config.JWT_ALGORITHM])