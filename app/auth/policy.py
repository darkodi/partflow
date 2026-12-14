"""Who may see what. Pure functions with no web code, so they are trivial to test.

Roles say WHAT KIND of action you may try (see require_roles in app/api/dependencies.py).
Ownership says WHICH records you may touch. Both checks are needed:
a supplier is allowed to read orders, but only their own company's.
"""

from app.auth.models import Role, User
from app.models import PurchaseOrder


def supplier_scope(user: User) -> int | None:
    """The one supplier whose orders this user may see, or None for "all suppliers"."""
    return user.supplier_id if user.role == Role.SUPPLIER else None


def can_view_order(user: User, order: PurchaseOrder) -> bool:
    scope = supplier_scope(user)
    return scope is None or order.supplier_id == scope
