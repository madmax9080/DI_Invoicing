"""Add sales tax and further tax to purchase receipt items.

Revision ID: d3f7a2c81b65
Revises: c9237fd4a12b
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d3f7a2c81b65"
down_revision: Union[str, None] = "c9237fd4a12b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "purchase_receipt_items",
        sa.Column(
            "sales_tax",
            sa.Numeric(precision=18, scale=2),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "purchase_receipt_items",
        sa.Column(
            "further_tax",
            sa.Numeric(precision=18, scale=2),
            server_default="0",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("purchase_receipt_items", "further_tax")
    op.drop_column("purchase_receipt_items", "sales_tax")
