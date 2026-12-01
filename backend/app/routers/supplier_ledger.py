from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.database import get_db
from app.dependencies.auth_dependency import get_current_user


router = APIRouter(prefix="/supplier-ledger", tags=["Supplier Ledger"])


class SupplierCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    opening_balance: Decimal = Field(
        default=Decimal("0"),
        max_digits=18,
        decimal_places=2,
    )


class SupplierPaymentCreate(BaseModel):
    paid_date: date
    amount: Decimal = Field(
        gt=Decimal("0"),
        max_digits=18,
        decimal_places=2,
    )
    payment_method: Optional[str] = Field(default=None, max_length=50)
    reference_number: Optional[str] = Field(default=None, max_length=150)
    notes: Optional[str] = Field(default=None, max_length=2000)


class OpeningBalanceUpdate(BaseModel):
    opening_balance: Decimal = Field(max_digits=18, decimal_places=2)


def _owned_client(
    db: Session,
    client_id: int,
    user_id: int,
) -> None:
    client = db.query(models.Client.id).filter(
        models.Client.id == client_id,
        models.Client.user_id == user_id,
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")


def _owned_supplier(
    db: Session,
    supplier_id: int,
    client_id: int,
    user_id: int,
) -> models.Supplier:
    supplier = (
        db.query(models.Supplier)
        .join(models.Client, models.Supplier.client_id == models.Client.id)
        .filter(
            models.Supplier.id == supplier_id,
            models.Supplier.client_id == client_id,
            models.Client.user_id == user_id,
        )
        .first()
    )
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
    return supplier


def _purchase_rows(
    db: Session,
    client_id: int,
    supplier_id: int,
    *,
    before: Optional[date] = None,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
):
    query = (
        db.query(
            models.PurchaseReceipt,
            func.coalesce(
                func.round(
                    func.sum(
                        models.PurchaseReceiptItem.quantity
                        * models.PurchaseReceiptItem.unit_cost
                    ),
                    2,
                ),
                0,
            ).label("amount"),
        )
        .outerjoin(
            models.PurchaseReceiptItem,
            models.PurchaseReceiptItem.receipt_id == models.PurchaseReceipt.id,
        )
        .filter(
            models.PurchaseReceipt.client_id == client_id,
            models.PurchaseReceipt.supplier_id == supplier_id,
        )
        .group_by(models.PurchaseReceipt.id)
    )
    if before is not None:
        query = query.filter(models.PurchaseReceipt.received_date < before)
    else:
        if from_date:
            query = query.filter(models.PurchaseReceipt.received_date >= from_date)
        if to_date:
            query = query.filter(models.PurchaseReceipt.received_date <= to_date)
    return query.order_by(
        models.PurchaseReceipt.received_date.asc(),
        models.PurchaseReceipt.id.asc(),
    ).all()


def _payment_rows(
    db: Session,
    client_id: int,
    supplier_id: int,
    *,
    before: Optional[date] = None,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
):
    query = db.query(models.SupplierPayment).filter(
        models.SupplierPayment.client_id == client_id,
        models.SupplierPayment.supplier_id == supplier_id,
    )
    if before is not None:
        query = query.filter(models.SupplierPayment.paid_date < before)
    else:
        if from_date:
            query = query.filter(models.SupplierPayment.paid_date >= from_date)
        if to_date:
            query = query.filter(models.SupplierPayment.paid_date <= to_date)
    return query.order_by(
        models.SupplierPayment.paid_date.asc(),
        models.SupplierPayment.id.asc(),
    ).all()


def _ledger_data(
    db: Session,
    client_id: int,
    supplier: models.Supplier,
    from_date: Optional[date],
    to_date: Optional[date],
) -> dict:
    opening_balance = Decimal(str(supplier.opening_balance or 0))
    if from_date:
        opening_balance += sum(
            (Decimal(str(amount or 0)) for _, amount in _purchase_rows(
                db,
                client_id,
                supplier.id,
                before=from_date,
            )),
            Decimal("0"),
        )
        opening_balance -= sum(
            (Decimal(str(payment.amount or 0)) for payment in _payment_rows(
                db,
                client_id,
                supplier.id,
                before=from_date,
            )),
            Decimal("0"),
        )

    events = [
        (
            receipt.received_date,
            0,
            receipt.id,
            "purchase",
            receipt,
            Decimal(str(amount or 0)),
        )
        for receipt, amount in _purchase_rows(
            db,
            client_id,
            supplier.id,
            from_date=from_date,
            to_date=to_date,
        )
    ]
    events.extend(
        (
            payment.paid_date,
            1,
            payment.id,
            "payment",
            payment,
            Decimal(str(payment.amount or 0)),
        )
        for payment in _payment_rows(
            db,
            client_id,
            supplier.id,
            from_date=from_date,
            to_date=to_date,
        )
    )
    events.sort(key=lambda event: event[:3])

    balance = opening_balance
    transactions = []
    for event_date, _, _, event_type, record, amount in events:
        if event_type == "purchase":
            debit = Decimal("0")
            credit = amount
            row = {
                "purchase_id": record.id,
                "payment_id": None,
                "date": event_date.isoformat(),
                "transaction_type": "Purchase receipt",
                "reference": record.supplier_reference,
                "payment_method": None,
                "notes": record.notes,
            }
        else:
            debit = amount
            credit = Decimal("0")
            row = {
                "purchase_id": None,
                "payment_id": record.id,
                "date": event_date.isoformat(),
                "transaction_type": "Payment",
                "reference": record.reference_number,
                "payment_method": record.payment_method,
                "notes": record.notes,
            }
        balance += credit - debit
        row.update(
            debit=float(debit),
            credit=float(credit),
            balance=float(balance),
        )
        transactions.append(row)

    return {
        "opening_balance": float(opening_balance),
        "closing_balance": float(balance),
        "transactions": transactions,
    }


@router.get("/suppliers")
def list_suppliers(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _owned_client(db, client_id, current_user["id"])
    suppliers = (
        db.query(models.Supplier)
        .filter(models.Supplier.client_id == client_id)
        .order_by(func.lower(models.Supplier.name), models.Supplier.id)
        .all()
    )
    return {
        "items": [
            {
                "id": supplier.id,
                "name": supplier.name,
                "opening_balance": float(supplier.opening_balance),
            }
            for supplier in suppliers
        ],
        "total": len(suppliers),
    }


@router.post(
    "/suppliers",
    status_code=status.HTTP_201_CREATED,
)
def create_supplier(
    payload: SupplierCreate,
    client_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _owned_client(db, client_id, current_user["id"])
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Supplier name is required")
    existing = db.query(models.Supplier.id).filter(
        models.Supplier.client_id == client_id,
        func.lower(models.Supplier.name) == name.lower(),
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A supplier with this name already exists",
        )
    supplier = models.Supplier(
        client_id=client_id,
        name=name,
        opening_balance=payload.opening_balance,
    )
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return {
        "id": supplier.id,
        "name": supplier.name,
        "opening_balance": float(supplier.opening_balance),
    }


@router.get("/{supplier_id}")
def get_supplier_ledger(
    supplier_id: int,
    client_id: int,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    if from_date and to_date and from_date > to_date:
        raise HTTPException(
            status_code=422,
            detail="From date must be on or before to date",
        )
    supplier = _owned_supplier(
        db,
        supplier_id,
        client_id,
        current_user["id"],
    )
    return {
        "supplier": {
            "id": supplier.id,
            "name": supplier.name,
            "opening_balance": float(supplier.opening_balance),
        },
        **_ledger_data(db, client_id, supplier, from_date, to_date),
    }


@router.put("/{supplier_id}/opening-balance")
def update_opening_balance(
    supplier_id: int,
    payload: OpeningBalanceUpdate,
    client_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _owned_supplier(db, supplier_id, client_id, current_user["id"])
    supplier = (
        db.query(models.Supplier)
        .filter(
            models.Supplier.id == supplier_id,
            models.Supplier.client_id == client_id,
        )
        .with_for_update()
        .first()
    )
    supplier.opening_balance = payload.opening_balance
    db.commit()
    return {"opening_balance": float(supplier.opening_balance)}


@router.post("/{supplier_id}/payments", status_code=status.HTTP_201_CREATED)
def create_supplier_payment(
    supplier_id: int,
    payload: SupplierPaymentCreate,
    client_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _owned_supplier(db, supplier_id, client_id, current_user["id"])
    db.query(models.Supplier).filter(
        models.Supplier.id == supplier_id,
        models.Supplier.client_id == client_id,
    ).with_for_update().first()
    payment = models.SupplierPayment(
        client_id=client_id,
        supplier_id=supplier_id,
        paid_date=payload.paid_date,
        amount=payload.amount,
        payment_method=payload.payment_method.strip() if payload.payment_method else None,
        reference_number=(
            payload.reference_number.strip()
            if payload.reference_number
            else None
        ),
        notes=payload.notes.strip() if payload.notes else None,
        created_by=current_user["id"],
    )
    db.add(payment)
    db.commit()
    return {"id": payment.id, "amount": float(payment.amount)}


@router.put("/{supplier_id}/payments/{payment_id}")
def update_supplier_payment(
    supplier_id: int,
    payment_id: int,
    payload: SupplierPaymentCreate,
    client_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _owned_supplier(db, supplier_id, client_id, current_user["id"])
    payment = (
        db.query(models.SupplierPayment)
        .filter(
            models.SupplierPayment.id == payment_id,
            models.SupplierPayment.supplier_id == supplier_id,
            models.SupplierPayment.client_id == client_id,
        )
        .with_for_update()
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="Supplier payment not found")
    payment.paid_date = payload.paid_date
    payment.amount = payload.amount
    payment.payment_method = payload.payment_method.strip() if payload.payment_method else None
    payment.reference_number = (
        payload.reference_number.strip()
        if payload.reference_number
        else None
    )
    payment.notes = payload.notes.strip() if payload.notes else None
    db.commit()
    return {"id": payment.id, "amount": float(payment.amount)}


@router.delete("/{supplier_id}/payments/{payment_id}")
def delete_supplier_payment(
    supplier_id: int,
    payment_id: int,
    client_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _owned_supplier(db, supplier_id, client_id, current_user["id"])
    payment = (
        db.query(models.SupplierPayment)
        .filter(
            models.SupplierPayment.id == payment_id,
            models.SupplierPayment.supplier_id == supplier_id,
            models.SupplierPayment.client_id == client_id,
        )
        .with_for_update()
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="Supplier payment not found")
    db.delete(payment)
    db.commit()
    return {"deleted": True, "payment_id": payment_id}
