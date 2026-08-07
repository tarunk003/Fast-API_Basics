from typing import List
from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.orm import Session

from core.database import get_db
from src.users.service import get_current_user
from src.users import service
from src.users.entities.dtos import UserOut, UserUpdate
from src.users.entities.model import User

user_routes = APIRouter(prefix="/users", tags=["users"])


@user_routes.get("/me", response_model=UserOut)
def get_me(authorization: str = Header(...), db: Session = Depends(get_db)):
    return service.get_current_user(authorization, db)


@user_routes.patch("/me", response_model=UserOut)
def update_me(
    body: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.update_user(current_user, body, db)


@user_routes.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.delete_user(current_user, db)


@user_routes.get("/", response_model=List[UserOut])
def get_all_users(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.get_all_users(db)


@user_routes.get("/{user_id}", response_model=UserOut)
def get_user_by_id(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.get_user_by_id(user_id, db)