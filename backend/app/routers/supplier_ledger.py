from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import Optional

import openpyxl
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import func
from sqlalchemy.orm import Session
from xml.sax.saxutils import escape

from app import models
from app.database import get_db
from app.dependencies.auth_dependency import get_current_user


router = APIRouter(prefix="/supplier-ledger", tags=["Supplier Ledger"])
REPORT_TIMEZONE = timezone(timedelta(hours=5))
SUPPLIER_BALANCE_NUMBER_FORMAT = '#,##0.00" Cr";#,##0.00" Dr";0.00'
SUPPLIER_BALANCE_CURRENCY_FORMAT = '"Rs. "#,##0.00" Cr";"Rs. "#,##0.00" Dr";"Rs. "0.00'


def _report_generated_at() -> str:
    return datetime.now(timezone.utc).astimezone(REPORT_TIMEZONE).strftime(
        "%d %b %Y, %H:%M:%S PKT"
    )


def _format_supplier_balance(value, include_currency: bool = False) -> str:
    balance = Decimal(str(value or 0))
    direction = "Cr" if balance > 0 else "Dr" if balance < 0 else ""
    formatted = f"{abs(balance):,.2f}"
    prefix = "Rs. " if include_currency else ""
    suffix = f" {direction}" if direction else ""
    return f"{prefix}{formatted}{suffix}"


def _supplier_ledger_description(row: dict) -> str:
    return row.get("notes") or "-"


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
                        + models.PurchaseReceiptItem.sales_tax
                        + models.PurchaseReceiptItem.further_tax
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


def _supplier_ledger_export_data(
    supplier_id: int,
    client_id: int,
    from_date: Optional[date],
    to_date: Optional[date],
    db: Session,
    user_id: int,
):
    if from_date and to_date and from_date > to_date:
        raise HTTPException(
            status_code=422,
            detail="From date must be on or before to date",
        )
    supplier = _owned_supplier(db, supplier_id, client_id, user_id)
    seller = db.query(models.Client).filter(
        models.Client.id == client_id,
        models.Client.user_id == user_id,
    ).first()
    if seller is None:
        raise HTTPException(status_code=404, detail="Seller not found.")
    ledger = _ledger_data(db, client_id, supplier, from_date, to_date)
    return seller, supplier, ledger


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


@router.get("/{supplier_id}/export/excel")
def export_supplier_ledger_excel(
    supplier_id: int,
    client_id: int,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    seller, supplier, ledger = _supplier_ledger_export_data(
        supplier_id,
        client_id,
        from_date,
        to_date,
        db,
        current_user["id"],
    )
    transactions = ledger["transactions"]
    total_debit = sum(row["debit"] for row in transactions)
    total_credit = sum(row["credit"] for row in transactions)
    generated_at = _report_generated_at()
    period = (
        f"{from_date.isoformat() if from_date else 'Beginning'} to "
        f"{to_date.isoformat() if to_date else 'Current'}"
    )

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Supplier Ledger"
    sheet.sheet_view.showGridLines = False

    navy_fill = PatternFill("solid", fgColor="17324D")
    blue_fill = PatternFill("solid", fgColor="2563EB")
    pale_fill = PatternFill("solid", fgColor="EEF5FC")
    stripe_fill = PatternFill("solid", fgColor="F7FAFD")
    white_font = Font(name="Aptos", color="FFFFFF", bold=True)
    title_font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    border_bottom = Border(bottom=Side(style="hair", color="DCE5EF"))

    for row_number, title in ((1, seller.sellerBusinessName or "-"), (2, "SUPPLIER LEDGER")):
        sheet.merge_cells(start_row=row_number, start_column=1, end_row=row_number, end_column=6)
        cell = sheet.cell(row_number, 1, title)
        cell.font = title_font if row_number == 1 else Font(
            name="Aptos", size=10, color="D8E8F7"
        )
        cell.alignment = Alignment(vertical="center")
        for column in range(1, 7):
            sheet.cell(row_number, column).fill = navy_fill
        sheet.row_dimensions[row_number].height = 34 if row_number == 1 else 22

    sheet.merge_cells("B4:F4")
    for column, value in ((1, "SELLER NTN/CNIC"), (2, seller.sellerNTNCNIC or "-")):
        sheet.cell(4, column).value = value
    sheet.cell(4, 1).font = Font(name="Aptos", size=9, bold=True, color="64748B")
    sheet.cell(4, 2).font = Font(name="Aptos", size=10, color="17324D")
    sheet.row_dimensions[4].height = 22

    metadata_rows = (
        (5, "SUPPLIER", supplier.name, "SUPPLIER ID", supplier.id),
        (6, "PERIOD", period, "GENERATED", generated_at),
    )
    for row_number, label, value, second_label, second_value in metadata_rows:
        sheet.cell(row_number, 1, label)
        sheet.merge_cells(start_row=row_number, start_column=2, end_row=row_number, end_column=3)
        sheet.cell(row_number, 2, value)
        sheet.cell(row_number, 4, second_label)
        sheet.merge_cells(start_row=row_number, start_column=5, end_row=row_number, end_column=6)
        sheet.cell(row_number, 5, second_value)
        for column in (1, 4):
            sheet.cell(row_number, column).font = Font(
                name="Aptos", size=9, bold=True, color="64748B"
            )
        for column in (2, 5):
            sheet.cell(row_number, column).font = Font(name="Aptos", size=10, color="17324D")
        sheet.row_dimensions[row_number].height = 22

    summary_items = (
        (8, 1, 3, "OPENING BALANCE", ledger["opening_balance"]),
        (8, 4, 6, "TOTAL DEBIT", total_debit),
        (11, 1, 3, "TOTAL CREDIT", total_credit),
        (11, 4, 6, "CLOSING BALANCE", ledger["closing_balance"]),
    )
    for label_row, start, end, label, value in summary_items:
        value_row = label_row + 1
        sheet.merge_cells(
            start_row=label_row, start_column=start, end_row=label_row, end_column=end
        )
        sheet.merge_cells(
            start_row=value_row, start_column=start, end_row=value_row, end_column=end
        )
        label_cell = sheet.cell(label_row, start, label)
        value_cell = sheet.cell(value_row, start, float(value or 0))
        label_cell.font = Font(name="Aptos", size=9, bold=True, color="52677D")
        label_cell.alignment = Alignment(horizontal="center", vertical="center")
        value_cell.font = Font(name="Aptos", size=13, bold=True, color="17324D")
        value_cell.alignment = Alignment(horizontal="center", vertical="center")
        value_cell.number_format = (
            SUPPLIER_BALANCE_CURRENCY_FORMAT
            if label in ("OPENING BALANCE", "CLOSING BALANCE")
            else '"Rs. "#,##0.00;[Red]-"Rs. "#,##0.00'
        )
        for row_number in (label_row, value_row):
            for column in range(start, end + 1):
                sheet.cell(row_number, column).fill = pale_fill
                sheet.cell(row_number, column).border = Border(
                    bottom=Side(style="thin", color="FFFFFF")
                )
        sheet.row_dimensions[label_row].height = 20
        sheet.row_dimensions[value_row].height = 28

    headers = [
        "Date",
        "Transaction",
        "Description",
        "Debit (Rs.)",
        "Credit (Rs.)",
        "Balance (Rs.)",
    ]
    header_row = 14
    for column, label in enumerate(headers, start=1):
        cell = sheet.cell(header_row, column, label)
        cell.fill = blue_fill
        cell.font = white_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.row_dimensions[header_row].height = 28

    for row in transactions:
        sheet.append(
            [
                date.fromisoformat(row["date"]),
                row["transaction_type"],
                _supplier_ledger_description(row),
                row["debit"],
                row["credit"],
                row["balance"],
            ]
        )

    first_data_row = header_row + 1
    last_data_row = header_row + len(transactions)
    for row_number in range(first_data_row, last_data_row + 1):
        sheet.cell(row_number, 1).number_format = "dd mmm yyyy"
        sheet.row_dimensions[row_number].height = 23
        for column in range(1, 7):
            cell = sheet.cell(row_number, column)
            cell.font = Font(name="Aptos", size=9, color="243B53")
            cell.border = border_bottom
            cell.alignment = Alignment(
                vertical="center",
                horizontal="right" if column >= 4 else "left",
                wrap_text=column in (2, 3),
            )
            if (row_number - first_data_row) % 2:
                cell.fill = stripe_fill

    total_row = last_data_row + 1
    sheet.cell(total_row, 2, "TOTALS")
    sheet.cell(total_row, 4, total_debit)
    sheet.cell(total_row, 5, total_credit)
    for cell in sheet[total_row]:
        cell.fill = pale_fill
        cell.font = Font(name="Aptos", size=10, bold=True, color="17324D")
        cell.border = Border(top=Side(style="thin", color="2563EB"))

    for row in sheet.iter_rows(
        min_row=first_data_row, max_row=total_row, min_col=4, max_col=6
    ):
        for cell in row:
            cell.number_format = (
                SUPPLIER_BALANCE_NUMBER_FORMAT
                if cell.column == 6
                else '#,##0.00;[Red]-#,##0.00'
            )
            cell.alignment = Alignment(horizontal="right", vertical="center")
    for column, width in enumerate((16, 25, 52, 18, 18, 20), start=1):
        sheet.column_dimensions[openpyxl.utils.get_column_letter(column)].width = width
    sheet.freeze_panes = f"A{first_data_row}"
    sheet.auto_filter.ref = f"A{header_row}:F{max(header_row, last_data_row)}"
    sheet.print_title_rows = f"{header_row}:{header_row}"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25
    sheet.page_margins.top = 0.5
    sheet.page_margins.bottom = 0.5
    sheet.print_area = f"A1:F{total_row}"

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    filename = f"Supplier_Ledger_{supplier.id}.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{supplier_id}/export/pdf")
def export_supplier_ledger_pdf(
    supplier_id: int,
    client_id: int,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    seller, supplier, ledger = _supplier_ledger_export_data(
        supplier_id,
        client_id,
        from_date,
        to_date,
        db,
        current_user["id"],
    )
    transactions = ledger["transactions"]
    total_debit = sum(row["debit"] for row in transactions)
    total_credit = sum(row["credit"] for row in transactions)
    generated_at = _report_generated_at()
    period = (
        f"{from_date.isoformat() if from_date else 'Beginning'} to "
        f"{to_date.isoformat() if to_date else 'Current'}"
    )

    page_size = A4
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=13 * mm,
        bottomMargin=18 * mm,
        title=f"Supplier Ledger - {supplier.name}",
        author="Powered by bizOrbit by Pegasus Solutions",
    )
    navy = colors.HexColor("#075B48")
    blue = colors.HexColor("#0F8262")
    teal = colors.HexColor("#08795F")
    pale = colors.HexColor("#F2F9F5")
    stripe = colors.HexColor("#F6FAF7")
    ink = colors.HexColor("#1F3A32")
    muted = colors.HexColor("#64748B")
    border = colors.HexColor("#D7E8DF")
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "SupplierLedgerTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=20,
        alignment=TA_LEFT,
        textColor=colors.white,
        spaceAfter=2,
    )
    eyebrow_style = ParagraphStyle(
        "SupplierLedgerEyebrow",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=9,
        alignment=TA_RIGHT,
        textColor=colors.white,
    )
    seller_style = ParagraphStyle(
        "SupplierLedgerSeller",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#F1F8F3"),
        splitLongWords=True,
    )
    meta_label_style = ParagraphStyle(
        "SupplierLedgerMetaLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=9,
        textColor=muted,
    )
    meta_value_style = ParagraphStyle(
        "SupplierLedgerMetaValue",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=ink,
        splitLongWords=True,
    )
    supplier_value_style = ParagraphStyle(
        "SupplierLedgerName",
        parent=meta_value_style,
        fontName="Helvetica-Bold",
    )
    summary_label_style = ParagraphStyle(
        "SupplierLedgerSummaryLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=9,
        textColor=muted,
    )
    summary_value_style = ParagraphStyle(
        "SupplierLedgerSummaryValue",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=navy,
    )
    section_style = ParagraphStyle(
        "SupplierLedgerSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=12,
        textColor=navy,
        spaceBefore=4,
        spaceAfter=6,
    )
    cell_style = ParagraphStyle(
        "SupplierLedgerCell",
        parent=styles["Normal"],
        fontSize=7.2,
        leading=9,
        textColor=ink,
        splitLongWords=True,
    )
    cell_right_style = ParagraphStyle(
        "SupplierLedgerCellRight",
        parent=cell_style,
        alignment=TA_RIGHT,
    )
    table_header_style = ParagraphStyle(
        "SupplierLedgerTableHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=8.5,
        textColor=colors.white,
    )
    table_header_right_style = ParagraphStyle(
        "SupplierLedgerTableHeaderRight",
        parent=table_header_style,
        alignment=TA_RIGHT,
    )

    story = [
        Table(
            [
                [
                    Paragraph(escape(str(seller.sellerBusinessName or "-")), title_style),
                    Paragraph("STATEMENT OF ACCOUNT", eyebrow_style),
                ],
                [
                    Paragraph("SUPPLIER LEDGER", seller_style),
                    Paragraph(
                        f"Seller NTN/CNIC: {escape(str(seller.sellerNTNCNIC or '-'))}",
                        ParagraphStyle(
                            "SupplierLedgerSellerMeta",
                            parent=seller_style,
                            alignment=TA_RIGHT,
                            fontSize=7,
                        ),
                    ),
                ],
            ],
            colWidths=[doc.width * 0.68, doc.width * 0.32],
            style=TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), navy),
                ("LINEBELOW", (0, -1), (-1, -1), 2, teal),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 11),
                ("RIGHTPADDING", (0, 0), (-1, -1), 11),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]),
        ),
        Spacer(1, 4 * mm),
    ]

    meta_table = Table(
        [
            [
                Paragraph("SUPPLIER", meta_label_style),
                Paragraph(escape(str(supplier.name or "-")), supplier_value_style),
                Paragraph("PERIOD", meta_label_style),
                Paragraph(escape(period), meta_value_style),
            ],
            [
                Paragraph("SUPPLIER ID", meta_label_style),
                Paragraph(str(supplier.id), meta_value_style),
                Paragraph("GENERATED", meta_label_style),
                Paragraph(escape(generated_at), meta_value_style),
            ],
        ],
        colWidths=[22 * mm, 60 * mm, 20 * mm, doc.width - 102 * mm],
    )
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), pale),
        ("BOX", (0, 0), (-1, -1), 0.5, border),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, border),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([meta_table, Spacer(1, 4 * mm)])

    summary_values = (
        ("OPENING BALANCE", ledger["opening_balance"], True),
        ("TOTAL DEBIT - PAYMENTS", total_debit, False),
        ("TOTAL CREDIT - PURCHASES", total_credit, False),
        ("CLOSING BALANCE", ledger["closing_balance"], True),
    )
    summary_table = Table(
        [
            [Paragraph(label, summary_label_style) for label, _, _ in summary_values],
            [
                Paragraph(
                    (
                        _format_supplier_balance(value, include_currency=True)
                        if is_balance
                        else f"Rs. {float(value or 0):,.2f}"
                    ),
                    summary_value_style,
                )
                for _, value, is_balance in summary_values
            ],
        ],
        colWidths=[doc.width / 4] * 4,
    )
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), pale),
        ("BOX", (0, 0), (-1, -1), 0.5, border),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([
        summary_table,
        Spacer(1, 6 * mm),
        Paragraph("TRANSACTION DETAILS", section_style),
    ])

    headers = ("Date", "Transaction", "Description", "Debit (Rs.)", "Credit (Rs.)", "Balance (Rs.)")
    table_data = [[
        Paragraph(
            escape(label),
            table_header_right_style if index >= 3 else table_header_style,
        )
        for index, label in enumerate(headers)
    ]]
    for row in transactions:
        table_data.append([
            Paragraph(
                date.fromisoformat(row["date"]).strftime("%d %b %Y"),
                cell_style,
            ),
            Paragraph(escape(str(row["transaction_type"] or "-")), cell_style),
            Paragraph(escape(_supplier_ledger_description(row)), cell_style),
            Paragraph(
                f"{float(row['debit']):,.2f}" if row["debit"] else "-",
                cell_right_style,
            ),
            Paragraph(
                f"{float(row['credit']):,.2f}" if row["credit"] else "-",
                cell_right_style,
            ),
            Paragraph(_format_supplier_balance(row["balance"]), cell_right_style),
        ])

    if not transactions:
        table_data.append([
            Paragraph("No transactions for the selected period.", cell_style),
            "",
            "",
            "",
            "",
            "",
        ])
    total_row = len(table_data)
    table_data.append([
        Paragraph(
            "TOTALS",
            ParagraphStyle(
                "SupplierLedgerTotalsLabel",
                parent=cell_style,
                fontName="Helvetica-Bold",
                textColor=navy,
            ),
        ),
        "",
        "",
        Paragraph(f"{total_debit:,.2f}", cell_right_style),
        Paragraph(f"{total_credit:,.2f}", cell_right_style),
        "",
    ])
    transaction_table = LongTable(
        table_data,
        colWidths=[19 * mm, 29 * mm, 66 * mm, 23 * mm, 23 * mm, 30 * mm],
        repeatRows=1,
        hAlign="LEFT",
    )
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, blue),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, total_row - 1), 0.35, border),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, total_row), (-1, total_row), pale),
        ("LINEABOVE", (0, total_row), (-1, total_row), 0.8, blue),
        ("SPAN", (0, total_row), (2, total_row)),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
    ]
    for row_index in range(1, total_row):
        if row_index % 2 == 0:
            table_style.append(("BACKGROUND", (0, row_index), (-1, row_index), stripe))
    if not transactions:
        table_style.append(("SPAN", (0, 1), (-1, 1)))
    transaction_table.setStyle(TableStyle(table_style))
    story.append(transaction_table)

    def draw_page(canvas, document):
        canvas.saveState()
        page_width, page_height = page_size
        canvas.setFillColor(blue)
        canvas.rect(0, page_height - 4 * mm, page_width, 4 * mm, fill=1, stroke=0)
        canvas.setStrokeColor(border)
        canvas.line(
            document.leftMargin,
            12 * mm,
            page_width - document.rightMargin,
            12 * mm,
        )
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(muted)
        canvas.drawString(
            document.leftMargin,
            8 * mm,
            f"Powered by bizOrbit by Pegasus Solutions  |  Generated {generated_at}",
        )
        canvas.drawRightString(
            page_width - document.rightMargin,
            8 * mm,
            f"Page {document.page}",
        )
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    buffer.seek(0)
    filename = f"Supplier_Ledger_{supplier.id}.pdf"
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
