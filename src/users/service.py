from src.users.entities.dtos import UserCreate


def register(body: UserCreate):
    return {"msg": "User created successfully", "user": body}