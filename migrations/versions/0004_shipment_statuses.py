"""shipment statuses: RECEIVED, CONFIRMED, REJECTED

A notice is RECEIVED when the API accepts it, then the worker marks it CONFIRMED or REJECTED.
(The earlier IN_TRANSIT and DELIVERED were never used: no code wrote a shipment before this.)

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# op.f() = "this name is final": without it the naming convention would add its prefix again.
NAME = op.f("ck_shipments_status_valid")


def upgrade() -> None:
    # Any old row must be mapped first, or the new constraint would refuse to be created.
    op.execute("UPDATE shipments SET status = 'RECEIVED' WHERE status NOT IN ('RECEIVED')")
    op.drop_constraint(NAME, "shipments", type_="check")
    op.create_check_constraint(NAME, "shipments", "status IN ('RECEIVED', 'CONFIRMED', 'REJECTED')")


def downgrade() -> None:
    op.execute("UPDATE shipments SET status = 'RECEIVED'")
    op.drop_constraint(NAME, "shipments", type_="check")
    op.create_check_constraint(
        NAME, "shipments", "status IN ('RECEIVED', 'IN_TRANSIT', 'DELIVERED')"
    )
