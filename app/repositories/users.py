"""Where users are stored. Same pattern as orders: a contract, plus memory and Postgres."""

from typing import Protocol
from uuid import UUID

from app.auth.models import User


class DuplicateEmailError(Exception):
    """A user with this email already exists."""


class UserRepository(Protocol):
    def add(self, user: User) -> None: ...

    def get_by_email(self, email: str) -> User | None: ...

    def get_by_id(self, user_id: UUID) -> User | None: ...


class InMemoryUserRepository:
    def __init__(self) -> None:
        self._users: dict[UUID, User] = {}

    def add(self, user: User) -> None:
        if self.get_by_email(user.email) is not None:
            raise DuplicateEmailError
        self._users[user.id] = user

    def get_by_email(self, email: str) -> User | None:
        return next((u for u in self._users.values() if u.email == email), None)

    def get_by_id(self, user_id: UUID) -> User | None:
        return self._users.get(user_id)
