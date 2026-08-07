from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.security import generate_access_token, hash_password, verify_password
from src.auth.dtos import AuthResponse, LoginRequest, SignUpRequest
from src.users.entities.model import User


def signup(payload: SignUpRequest, db: Session) -> AuthResponse:
    normalized_email = payload.email.lower().strip()

    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

    user = User(
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    access_token = generate_access_token(user.id)
    return AuthResponse(access_token=access_token)

def login(payload: LoginRequest, db: Session) -> AuthResponse:
    normalized_email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    access_token = generate_access_token(user.id)
    return AuthResponse(access_token=access_token)