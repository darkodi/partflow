"""Users stored in PostgreSQL."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Role, User
from app.db.models import UserRow
from app.repositories.users import DuplicateEmailError

EMAIL_UNIQUE = "uq_users_email"


def _to_domain(row: UserRow) -> User:
    return User(
        id=row.id,
        email=row.email,
        password_hash=row.password_hash,
        role=Role(row.role),
        supplier_id=row.supplier_id,
    )


class PostgresUserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, user: User) -> None:
        self._session.add(
            UserRow(
                id=user.id,
                email=user.email,
                password_hash=user.password_hash,
                role=user.role.value,
                supplier_id=user.supplier_id,
            )
        )
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            diag = getattr(exc.orig, "diag", None)
            if getattr(diag, "constraint_name", None) == EMAIL_UNIQUE:
                raise DuplicateEmailError from exc
            raise

    def get_by_email(self, email: str) -> User | None:
        # A bound parameter, never string-building: no SQL injection through the email.
        row = self._session.scalar(select(UserRow).where(UserRow.email == email))
        return _to_domain(row) if row else None

    def get_by_id(self, user_id: UUID) -> User | None:
        row = self._session.get(UserRow, user_id)
        return _to_domain(row) if row else None
