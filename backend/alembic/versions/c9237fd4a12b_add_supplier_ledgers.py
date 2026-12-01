"""Add supplier ledgers and link purchase receipts.

Revision ID: c9237fd4a12b
Revises: 7b3a9d2c4e61
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9237fd4a12b"
down_revision: Union[str, None] = "7b3a9d2c4e61"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "suppliers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("client_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column(
            "opening_balance",
            sa.Numeric(precision=18, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_id", "name", name="uq_supplier_name_per_client"),
    )
    op.create_index("ix_suppliers_id", "suppliers", ["id"])
    op.create_index("ix_suppliers_client_id", "suppliers", ["client_id"])

    op.execute(
        """
        INSERT INTO suppliers (client_id, name)
        SELECT client_id, MIN(TRIM(supplier_name))
        FROM purchase_receipts
        WHERE TRIM(supplier_name) <> ''
        GROUP BY client_id, LOWER(TRIM(supplier_name))
        """
    )
    op.add_column(
        "purchase_receipts",
        sa.Column("supplier_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_purchase_receipts_supplier_id_suppliers",
        "purchase_receipts",
        "suppliers",
        ["supplier_id"],
        ["id"],
    )
    op.create_index(
        "ix_purchase_receipts_supplier_id",
        "purchase_receipts",
        ["supplier_id"],
    )
    op.execute(
        """
        UPDATE purchase_receipts
        SET supplier_id = (
            SELECT suppliers.id
            FROM suppliers
            WHERE suppliers.client_id = purchase_receipts.client_id
              AND LOWER(TRIM(suppliers.name)) = LOWER(TRIM(purchase_receipts.supplier_name))
            LIMIT 1
        )
        WHERE TRIM(purchase_receipts.supplier_name) <> ''
        """
    )

    op.create_table(
        "supplier_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("client_id", sa.Integer(), nullable=False),
        sa.Column("supplier_id", sa.Integer(), nullable=False),
        sa.Column("paid_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("payment_method", sa.String(length=50), nullable=True),
        sa.Column("reference_number", sa.String(length=150), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_supplier_payments_id", "supplier_payments", ["id"])
    op.create_index(
        "ix_supplier_payments_client_id",
        "supplier_payments",
        ["client_id"],
    )
    op.create_index(
        "ix_supplier_payments_supplier_id",
        "supplier_payments",
        ["supplier_id"],
    )
    op.create_index(
        "ix_supplier_payments_paid_date",
        "supplier_payments",
        ["paid_date"],
    )


def downgrade() -> None:
    op.drop_table("supplier_payments")
    op.drop_index(
        "ix_purchase_receipts_supplier_id",
        table_name="purchase_receipts",
    )
    op.drop_constraint(
        "fk_purchase_receipts_supplier_id_suppliers",
        "purchase_receipts",
        type_="foreignkey",
    )
    op.drop_column("purchase_receipts", "supplier_id")
    op.drop_table("suppliers")
