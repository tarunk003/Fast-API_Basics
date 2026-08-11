from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session
from core.database import get_db
from core.security import hash_password
from src.users.entities.dtos import UserUpdate
from src.users.entities.model import User
from jose import ExpiredSignatureError, JWTError
from core.security import decode_access_token
from fastapi import Header

def get_current_user(
    authorization: str = Header(...),
    db: Session = Depends(get_db),
):

# Predefine a reusable 401 exception, so we don't repeat this HTTPException everywhere below.
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
    )
# Check the header actually starts with "Bearer" — this is the expected format:
# Authorization: Bearer <token>
# If someone sends the header without "Bearer" (e.g. just the raw token), reject it immediately.

    if not authorization.startswith("Bearer"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header format",
        )
# Split the header on the first space: ["Bearer", "<token>"]
# [1] grabs just the token part, discarding the "Bearer" prefix.

    token = authorization.split(" ", 1)[1]

    try:
# Decode and verify the JWT:
    # - checks the signature was signed with our JWT_SECRET
    # - checks the token hasn't expired
    # Returns the decoded payload dict if valid 
        payload = decode_access_token(token)
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has expired")
    except JWTError:
        raise credentials_exception

    user = db.query(User).filter(User.id == int(user_id)).first()
    if user is None:
        raise credentials_exception

    return user


def update_user(user: User, body: UserUpdate, db: Session) -> User:
    if body.email is not None:
        normalized_email = body.email.lower().strip()
        existing = db.query(User).filter(
            User.email == normalized_email, User.id != user.id
        ).first()
        if existing:
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
        user.email = normalized_email

    if body.full_name is not None:
        user.full_name = body.full_name

    if body.password is not None:
        user.hashed_password = hash_password(body.password)

    if body.is_active is not None:
        user.is_active = body.is_active

    db.commit()
    db.refresh(user)
    return user


def delete_user(user: User, db: Session) -> None:
    db.delete(user)
    db.commit()


def get_all_users(db: Session) -> list[User]:
    return db.query(User).all()


def get_user_by_id(user_id: int, db: Session) -> User:
    from fastapi import HTTPException, status
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user