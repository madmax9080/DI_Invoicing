from datetime import date
from openpyxl.styles import Font, Alignment
from openpyxl.utils import get_column_letter
from io import BytesIO
from typing import Optional
from sqlalchemy import func
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, selectinload
from app.routers.dashboard import get_cache, get_fiscal_range
from app.dependencies.auth_dependency import get_current_user
from ..dependencies.fbr import get_fbr_client_secure
from ..database import get_db
from .. import models
from ..models import Buyer, Invoice, InvoiceItem
from fastapi.responses import StreamingResponse
import openpyxl
import qrcode
from sqlalchemy.orm import Session
from pathlib import Path
from io import BytesIO
from app.services.pdf_service import generate_invoice_pdf_rl
from app.services.cache import get_cache, set_cache

router = APIRouter(prefix="/reports", tags=["Reports"])
BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = BASE_DIR / "templates"
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


def get_month_date_range(month: str) -> tuple[date, date]:
    year, month_num = map(int, month.split("-"))
    if year < 1:
        raise HTTPException(
            status_code=422,
            detail="Month must include a valid year."
        )
    start = date(year, month_num, 1)
    end = date(year + (month_num // 12), (month_num % 12) + 1, 1)
    return start, end


def _invoice_status_filter(status: str):
    if status == "failed":
        return Invoice.status.in_(("failed", "invalid"))
    return Invoice.status == status


@router.get("/sales-by-buyer")
def sales_by_buyer(
    fy: str | None = None,
    db: Session = Depends(get_db),
    fbr = Depends(get_fbr_client_secure)
):
    client_id = fbr.client_id
    # cache_key = f"reports:{client_id}:sales_by_buyer:{fy or 'current'}"
    # cached = get_cache(cache_key)
    # if cached:
    #     return cached
    fiscal_start, fiscal_end, fiscal_label = get_fiscal_range(fy)
    subq = (
        db.query(
            Invoice.buyer_id.label("buyer_id"),
            func.sum(InvoiceItem.totalValues).label("total")
        )
        .join(InvoiceItem, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            Invoice.client_id == client_id,
            Invoice.status == "posted",
            Invoice.invoiceDate.between(fiscal_start, fiscal_end)
        )
        .group_by(Invoice.buyer_id)
        .subquery()
    )
    results = (
        db.query(
            Buyer.name,
            subq.c.total
        )
        .join(subq, Buyer.id == subq.c.buyer_id)
        .order_by(subq.c.total.desc())
        .limit(15)
        .all()
    )
    output = {
        "fiscal_year": fiscal_label,
        "labels": [r.name or "Unknown" for r in results],
        "series": [float(r.total or 0) for r in results]
    }
    # set_cache(cache_key, output)
    return output

@router.get("/invoices")
def reports_invoices(
    fy: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(10, ge=1, le=200),
    status: Optional[str] = Query(None),
    buyer_name: Optional[str] = Query(None, max_length=100),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    month: Optional[str] = Query(None, pattern=MONTH_PATTERN),
    db: Session = Depends(get_db),
    fbr = Depends(get_fbr_client_secure)
):
    client_id = fbr.client_id
    fiscal_start, fiscal_end, _ = get_fiscal_range(fy)
    base_filter = [
        Invoice.client_id == client_id,
        Invoice.invoiceDate.between(fiscal_start, fiscal_end)
    ]
    if status:
        base_filter.append(_invoice_status_filter(status))
    if buyer_name and buyer_name.strip():
        base_filter.append(
            Invoice.buyerBusinessName.ilike(
                f"%{buyer_name.strip()}%"
            )
        )
    if month:
        start, end = get_month_date_range(month)
        base_filter.append(Invoice.invoiceDate >= start)
        base_filter.append(Invoice.invoiceDate < end)
    else:
        if date_from:
            base_filter.append(Invoice.invoiceDate >= date_from)
        if date_to:
            base_filter.append(Invoice.invoiceDate <= date_to)
    total = db.query(func.count(Invoice.id)).filter(*base_filter).scalar()
    invoices = (
        db.query(Invoice)
        .options(selectinload(Invoice.items))
        .filter(*base_filter)
        .order_by(Invoice.invoiceDate.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    def serialize_item(item: InvoiceItem) -> dict:
        return {
            "id": item.id,
            "invoice_id": item.invoice_id,
            "hsCode": item.hsCode,
            "productDescription": item.productDescription,
            "uom": item.uom,
            "quantity": float(item.quantity or 0),
            "rate": item.rate,
            "itemRate": float(item.itemRate or 0),
            "valueSalesExcludingST": float(item.valueSalesExcludingST or 0),
            "salesTaxApplicable": float(item.salesTaxApplicable or 0),
            "salesTaxWithheldAtSource": float(item.salesTaxWithheldAtSource or 0),
            "furtherTax": float(item.furtherTax or 0),
            "extraTax": float(item.extraTax or 0),
            "fedPayable": float(item.fedPayable or 0),
            "discount": float(item.discount or 0),
            "tax236HRate": float(item.tax236HRate or 0),
            "tax236H": float(item.tax236H or 0),
            "sroScheduleNo": item.sroScheduleNo,
            "sroItemSerialNo": item.sroItemSerialNo,
            "saleType": item.saleType,
            "totalValues": float(item.totalValues or 0),
            "fixedNotifiedValueOrRetailPrice": float(item.fixedNotifiedValueOrRetailPrice or 0)
        }
 
    def serialize_invoice(invoice: Invoice) -> dict:
        return {
            "id": invoice.id,
            "invoiceRefNo": invoice.invoiceRefNo,
            "internal_invoice_no": invoice.internal_invoice_no,
            "fbrInvoiceNo": invoice.fbrInvoiceNo,
            "invoiceType": invoice.invoiceType,
            "invoiceDate": invoice.invoiceDate.isoformat() if invoice.invoiceDate else None,
            "created_at": invoice.created_at.isoformat() if invoice.created_at else None,
            "sellerNTNCNIC": invoice.sellerNTNCNIC,
            "sellerBusinessName": invoice.sellerBusinessName,
            "sellerProvince": invoice.sellerProvince,
            "sellerAddress": invoice.sellerAddress,
            "buyerNTNCNIC": invoice.buyerNTNCNIC,
            "buyerBusinessName": invoice.buyerBusinessName,
            "buyerProvince": invoice.buyerProvince,
            "buyerAddress": invoice.buyerAddress,
            "buyerRegistrationType": invoice.buyerRegistrationType,
            "scenarioId": invoice.scenarioId,
            "buyer_id": invoice.buyer_id,
            "client_id": invoice.client_id,
            "status": invoice.status,
            "request_payload": invoice.request_payload,
            "response_data": invoice.response_data,
            "error_message": invoice.error_message,
            "updated_at": invoice.updated_at.isoformat() if invoice.updated_at else None,
            "printed_count": invoice.printed_count,
            "last_printed_at": invoice.last_printed_at.isoformat() if invoice.last_printed_at else None,
            "items": [serialize_item(item) for item in invoice.items]
        }

    return {
        "data": [serialize_invoice(inv) for inv in invoices],
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page
    }

@router.get("/export/excel")
def export_excel(
    fy: str,
    status: Optional[str] = None,
    buyer_name: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    month: Optional[str] = Query(None, pattern=MONTH_PATTERN),
    db: Session = Depends(get_db),
    fbr = Depends(get_fbr_client_secure)
):  
    query = db.query(Invoice).filter(
        Invoice.client_id == fbr.client_id
    )
    if status:
        query = query.filter(_invoice_status_filter(status))
    if buyer_name and buyer_name.strip():
        query = query.filter(
            Invoice.buyerBusinessName.ilike(
                f"%{buyer_name.strip()}%"
            )
        )
    if month:
        month_start, month_end = get_month_date_range(month)
        query = query.filter(
            Invoice.invoiceDate >= month_start,
            Invoice.invoiceDate < month_end
        )
    else:
        if date_from:
            query = query.filter(Invoice.invoiceDate >= date_from)
        if date_to:
            query = query.filter(Invoice.invoiceDate <= date_to)
    if fy:
        start_year = int(fy.split("-")[0])
        query = query.filter(
            Invoice.invoiceDate >= date(start_year, 7, 1),
            Invoice.invoiceDate <= date(start_year + 1, 6, 30)
        )
    invoices = query.order_by(
        Invoice.invoiceDate.desc()
    ).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales Report"
    headers = [
        "Date",
        "FBR Invoice No",
        "System Inv. No",
        "Inv. Ref No.(for Debit Inv)",
        "Buyer Business Name",
        "Buyer NTN/CNIC",
        "Reg. Status",
        "Invoice Status",
        "HS Code",
        "Product",
        "Qty",
        "UOM",
        "Sale Type",
        "Value Excl ST",
        "Fixed Retail Price",
        "Rate",
        "Sales Tax",
        "STWH",
        "Further Tax",
        "Extra Tax",
        "FED Payable",
        "Discount",
        "SRO Schedule Number",
        "SRO Item Sr. No.",
        "Total"
    ]
    ws.append(headers)
    for col in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
    total_columns = (11, 14, 15, 17, 18, 19, 20, 21, 22, 25)
    totals = {column: 0 for column in total_columns}
    for inv in invoices:
        for item in inv.items:
            row = [
                inv.invoiceDate.strftime("%d-%m-%Y"),
                inv.fbrInvoiceNo,
                inv.internal_invoice_no,
                inv.invoiceRefNo,
                inv.buyerBusinessName,
                inv.buyerNTNCNIC,
                inv.buyerRegistrationType,
                inv.status,
                item.hsCode,
                item.productDescription,
                float(item.quantity or 0),
                item.uom,
                item.saleType,
                float(item.valueSalesExcludingST or 0),
                float(item.fixedNotifiedValueOrRetailPrice or 0),
                item.rate,
                float(item.salesTaxApplicable or 0),
                float(item.salesTaxWithheldAtSource or 0),
                float(item.furtherTax or 0),
                item.extraTax,
                float(item.fedPayable or 0),
                float(item.discount or 0),
                item.sroScheduleNo,
                item.sroItemSerialNo,
                float(item.totalValues or 0)
            ]
            ws.append(row)
            if inv.status != "cancelled":
                for column in total_columns:
                    totals[column] += float(row[column - 1] or 0)
    total_row = ["TOTAL"] + [None] * (len(headers) - 1)
    for column, total in totals.items():
        total_row[column - 1] = total
    ws.append(total_row)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    for col in ws.columns:
        max_length = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            try:
                if cell.value:
                    max_length = max(
                        max_length,
                        len(str(cell.value))
                    )
            except:
                pass
        ws.column_dimensions[col_letter].width = max_length + 3
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type=
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition":
            "attachment; filename=sales_report.xlsx"
        }
    )

def format_pk(value):
    if value is None:
        return "0.00"
    return "{:,.2f}".format(float(value))

@router.get("/pdf/{invoice_id}")
async def generate_invoice_pdf(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    invoice = db.query(Invoice).join(models.Client).filter(
        Invoice.id == invoice_id,
        models.Client.user_id == current_user["id"]
    ).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    items = db.query(InvoiceItem).filter(
        InvoiceItem.invoice_id == invoice.id
    ).all()
    item_rows = []
    subtotal_for_grand_total = 0
    total_sales_tax = 0
    total_discount = 0
    total_further_tax = 0
    st_wh = 0
    total_extra_tax = 0
    total_fed = 0
    total_236h = 0
    sale_type = ""
    tax236h_rates = set()
    for item in items:
        is_third_schedule_item = (
            "3rd schedule" in str(item.saleType or "").lower()
        )
        if is_third_schedule_item:
            subtotal_for_grand_total += float(
                item.fixedNotifiedValueOrRetailPrice or 0
            )
        else:
            subtotal_for_grand_total += float(
                item.valueSalesExcludingST
            )
        total_sales_tax += float(item.salesTaxApplicable)
        total_discount += float(item.discount or 0)
        total_further_tax += float(item.furtherTax or 0)
        st_wh += float(item.salesTaxWithheldAtSource)
        total_extra_tax += float(item.extraTax or 0)
        total_fed += float(item.fedPayable or 0)
        total_236h += float(item.tax236H or 0)
        if item.tax236HRate and float(item.tax236HRate) > 0:
            tax236h_rates.add(float(item.tax236HRate))
        sale_type += str(item.saleType)
        item_rows.append({
            "hs_code": item.hsCode,
            "description": item.productDescription,
            "sale_type": item.saleType,
            "quantity": float(item.quantity),
            "item_rate": float(item.itemRate),
            "retail_price": float(
                item.fixedNotifiedValueOrRetailPrice or 0
            ),
            "sro_sched": item.sroScheduleNo,
            "sro_item_sr": item.sroItemSerialNo,
            "sale_type": item.saleType,
            "uom": item.uom,
            "rate": item.rate,
            "value_excl": float(item.valueSalesExcludingST),
            "sales_tax": float(item.salesTaxApplicable),
            "total": float(item.totalValues)
        })
    grand_total = (
            subtotal_for_grand_total
        + total_sales_tax
        + total_further_tax
        + total_extra_tax
        + total_fed
        + total_236h
        - total_discount
        - st_wh
    )
    qr_text = invoice.fbrInvoiceNo or invoice.internal_invoice_no or ""
    qr_img = qrcode.make(qr_text)
    qr_buffer = BytesIO()
    qr_img.save(qr_buffer, format="PNG")
    qr_buffer.seek(0)
    data = {
        "seller_name": invoice.sellerBusinessName,
        "seller_address": invoice.sellerAddress,
        "seller_ntn": invoice.sellerNTNCNIC,
        "seller_strn": invoice.sellerSTRN,
        "province": invoice.sellerProvince,
        "buyer_name": invoice.buyerBusinessName,
        "buyer_address": invoice.buyerAddress,
        "buyer_ntn": invoice.buyerNTNCNIC,
        "buyer_strn": invoice.buyerSTRN,
        "invoice_no": invoice.fbrInvoiceNo or invoice.internal_invoice_no,
        "fbr_invoice_no": invoice.fbrInvoiceNo,
        "internal_invoice_no": invoice.internal_invoice_no,
        "is_draft": invoice.status in ("pending", "draft"),
        "date": invoice.invoiceDate.strftime('%d-%m-%Y'),
        "sale_type": invoice.invoiceType,
        "items": [{
            "hs_code": i["hs_code"],
            "description": i["description"],
            "sale_type": i["sale_type"],
            "quantity": i["quantity"],
            "item_rate": i["item_rate"],
            "retail_price": i["retail_price"],
            "uom": i["uom"],
            "rate": i["rate"],
            "sales_tax": i["sales_tax"],
            "sro": i["sro_sched"],
            "sro_item": i["sro_item_sr"],
            "value_excl": i["value_excl"],
        } for i in item_rows],
        "sales_tax": total_sales_tax,
        "further_tax": total_further_tax,
        "extra_tax": total_extra_tax,
        "fed": total_fed,
        "tax236H": total_236h,
        "tax236HRates": sorted(tax236h_rates),
        "discount": total_discount,
        "st_wh": st_wh,
        "grand_total": grand_total,
        "qr": qr_buffer,
        "logo": str(BASE_DIR / "static/images/fbr_logo.png")
    }
    print("PDF SELLER STRN:", invoice.sellerSTRN)
    print("PDF BUYER STRN:", invoice.buyerSTRN)
    print("PDF DATA SELLER STRN:", data.get("seller_strn"))
    print("PDF DATA BUYER STRN:", data.get("buyer_strn"))
    pdf_bytes = generate_invoice_pdf_rl(data)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=invoice_{invoice.fbrInvoiceNo}.pdf"
        }
    )