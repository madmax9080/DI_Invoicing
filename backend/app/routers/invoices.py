import io
import json
import copy
from fastapi import APIRouter, Body, Depends, HTTPException, status, Query
from fastapi.responses import StreamingResponse
import asyncio
import pandas as pd
from sqlalchemy.orm import joinedload
from sqlalchemy.orm import Session
from typing import Dict, List, Optional
import logging
from decimal import Decimal
from app.services.excel_parser import parse_excel
from app.services.invoice_builder import (
    build_invoice_payloads_from_excel,
    calculate_invoice_totals,
)
from app.dependencies.auth_dependency import get_current_user
from ..dependencies.fbr import get_fbr_client_secure
from ..database import get_db
from .. import crud, models
from ..schemas import InvoiceCreate, InvoiceOut
from ..fbr_client import FBRClient
from datetime import date, datetime
from fastapi import UploadFile, File
from pydantic import ValidationError
from app.services.fbr_service import extract_fbr_invoice_numbers, post_to_fbr
from app.services.cache import clear_cache
from app.database import SessionLocal
from app.config import TEST_MODE

router = APIRouter(prefix="/invoices", tags=["invoices"])
logger = logging.getLogger(__name__)   
SEM_LIMIT = 2
EXCEL_VALIDATION_CONCURRENCY = 3


def _validate_invoice_products(
    db: Session,
    client_id: int,
    invoice: InvoiceCreate,
) -> None:
    product_ids = {
        item.productId
        for item in invoice.items
        if item.productId is not None
    }
    if not product_ids:
        return
    owned_ids = {
        product_id
        for (product_id,) in db.query(models.Product.id).filter(
            models.Product.client_id == client_id,
            models.Product.id.in_(product_ids),
        ).all()
    }
    if owned_ids != product_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An invoice product is not available for this business",
        )
    if invoice.invoiceType.value == "Sale Invoice":
        raw_material = db.query(models.Product.name).filter(
            models.Product.client_id == client_id,
            models.Product.id.in_(product_ids),
            models.Product.product_type != "finished_good",
        ).first()
        if raw_material:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{raw_material.name} is not a finished good and cannot be sold",
            )


def _lock_invoice_products(
    db: Session,
    client_id: int,
    invoice: InvoiceCreate,
) -> tuple[dict[int, models.Product], dict[int, Decimal]]:
    quantities: dict[int, Decimal] = {}
    for item in invoice.items:
        if item.productId is None:
            continue
        quantities[item.productId] = quantities.get(
            item.productId, Decimal("0")
        ) + Decimal(str(item.quantity))
    if not quantities:
        return {}, {}
    products = (
        db.query(models.Product)
        .filter(
            models.Product.client_id == client_id,
            models.Product.id.in_(quantities),
        )
        .order_by(models.Product.id)
        .with_for_update()
        .all()
    )
    products_by_id = {product.id: product for product in products}
    if products_by_id.keys() != quantities.keys():
        raise ValueError("An invoice product is no longer available")
    for product in products_by_id.values():
        if product.product_type != "finished_good":
            raise ValueError(
                f"{product.name} is not a finished good and cannot be sold"
            )
    return products_by_id, quantities


def _lock_invoice_products_for_existing(
    db: Session,
    invoice: models.Invoice,
) -> dict[int, models.Product]:
    product_ids = {
        item.product_id
        for item in invoice.items
        if item.product_id is not None
    }
    if not product_ids:
        return {}
    products = (
        db.query(models.Product)
        .filter(
            models.Product.client_id == invoice.client_id,
            models.Product.id.in_(product_ids),
        )
        .order_by(models.Product.id)
        .with_for_update()
        .all()
    )
    return {product.id: product for product in products}

# @router.post("/post", status_code=status.HTTP_201_CREATED)
# async def post_invoice_to_fbr(
#     invoice: InvoiceCreate,
#     fbr_client: FBRClient = Depends(get_fbr_client_secure),
#     db: Session = Depends(get_db),
#     current_user=Depends(get_current_user),
# ):
#     client_id = fbr_client.client_id
#     internal_invoice_no = invoice.internalInvoiceNo
#     if not internal_invoice_no:
#         raise HTTPException(
#             status_code=400,
#             detail="Internal invoice number is required"
#         )
#     raw_payload = invoice.model_dump(mode="json")
#     seller_strn = raw_payload.get("sellerSTRN")
#     buyer_strn = raw_payload.get("buyerSTRN")
#     payload = raw_payload.copy()
#     payload.pop("internalInvoiceNo", None)  # ✅ internal only
#     existing = (
#         db.query(models.Invoice)
#         .filter(
#             models.Invoice.client_id == client_id,
#             models.Invoice.internal_invoice_no == internal_invoice_no
#         )
#         .first()
#     )
#     if existing:
#         if existing.status == "posted":
#             return {
#                 "status": "already_posted",
#                 "invoiceId": existing.id,
#                 "fbrInvoiceNumber": existing.fbrInvoiceNo,
#             }
#         if existing.status == "posting":
#             raise HTTPException(
#                 status_code=409,
#                 detail="Invoice is already being processed",
#             )
#         buyer = crud.get_or_create_buyer(db, payload, client_id, current_user["id"])
#         existing.invoiceRefNo = payload.get("invoiceRefNo")
#         existing.invoiceType = payload["invoiceType"]
#         existing.invoiceDate = datetime.fromisoformat(payload["invoiceDate"])
#         existing.sellerNTNCNIC = payload["sellerNTNCNIC"]
#         existing.sellerSTRN = seller_strn
#         existing.sellerBusinessName = payload["sellerBusinessName"]
#         existing.sellerProvince = payload["sellerProvince"]
#         existing.sellerAddress = payload.get("sellerAddress")
#         existing.buyerNTNCNIC = payload.get("buyerNTNCNIC")
#         existing.buyerSTRN = buyer_strn
#         existing.buyerBusinessName = payload.get("buyerBusinessName")
#         existing.buyerProvince = payload.get("buyerProvince")
#         existing.buyerAddress = payload.get("buyerAddress")
#         existing.buyerRegistrationType = payload.get("buyerRegistrationType")
#         existing.scenarioId = payload.get("scenarioId")
#         existing.status = "posting"
#         existing.request_payload = payload
#         existing.response_data = None
#         existing.error_message = None
#         existing.fbrInvoiceNo = None
#         existing.buyer_id = buyer.id if buyer else None
#         db.query(models.InvoiceItem).filter(models.InvoiceItem.invoice_id == existing.id).delete(synchronize_session=False)
#         for item in payload["items"]:
#             db_item = models.InvoiceItem(
#                 invoice_id=existing.id,
#                 hsCode=item["hsCode"],
#                 productDescription=item["productDescription"],
#                 uom=item.get("uoM"),
#                 quantity=item["quantity"],
#                 rate=item["rate"],
#                 valueSalesExcludingST=item["valueSalesExcludingST"],
#                 salesTaxApplicable=item["salesTaxApplicable"],
#                 furtherTax=item.get("furtherTax"),
#                 extraTax=crud.normalize_for_db(item.get("extraTax")),
#                 fedPayable=item.get("fedPayable"),
#                 discount=item.get("discount"),
#                 tax236HRate=item.get("tax236HRate"),
#                 tax236H=item.get("tax236H"),
#                 totalValues=item.get("totalValues"),
#                 fixedNotifiedValueOrRetailPrice=item.get("fixedNotifiedValueOrRetailPrice"),
#                 salesTaxWithheldAtSource=item.get("salesTaxWithheldAtSource"),
#                 sroScheduleNo=item.get("sroScheduleNo", ""),
#                 sroItemSerialNo=item.get("sroItemSerialNo", ""),
#                 saleType=item.get("saleType"),
#             )
#             db.add(db_item)
#         db.commit()
#         db.refresh(existing)
#         db_invoice = existing
#     else:
#         db_invoice = crud.create_invoice(
#             db=db,
#             payload=payload,
#             response_data=None,
#             status="posting",
#             client_id=client_id,
#             internal_invoice_no=internal_invoice_no,
#             user_id=current_user["id"],
#         )
#         fbr_payload = payload.copy()
#         fbr_payload.pop("sellerSTRN", None)
#         fbr_payload.pop("buyerSTRN", None)
#     try:
#         fbr_response = await fbr_client.post_invoice(payload)
#         validation = fbr_response.get("validationResponse", {})
#         business_status = validation.get("status")
#         if business_status == "Invalid":
#             db_invoice.status = "invalid"
#             db_invoice.response_data = fbr_response
#             db_invoice.error_message = validation.get("error")
#             db.commit()
#             return {
#                 "status": "invalid",
#                 "fbr_response": fbr_response,
#             }
#         extracted = extract_fbr_invoice_numbers(fbr_response)
#         db_invoice.status = "posted"
#         db_invoice.response_data = fbr_response
#         db_invoice.fbrInvoiceNo = extracted["invoiceNumber"]
#         db_invoice.error_message = None
#         db.commit()
#         clear_cache(f"dashboard:{client_id}:")
#         clear_cache(f"reports:{client_id}:")
#         db.refresh(db_invoice)
#         return {
#             "status": "success",
#             "fbr_response": fbr_response,
#             "fbrInvoiceNumber": extracted["invoiceNumber"],
#             "itemInvoiceNumbers": extracted["itemInvoiceNumbers"],
#             "invoiceId": db_invoice.id,
#         }
#     except Exception as exc:
#         db_invoice.status = "failed"
#         db_invoice.error_message = str(exc)
#         db.commit()
#         raise HTTPException(
#             status_code=502,
#             detail=str(exc)
#         )

@router.post("/post", status_code=status.HTTP_201_CREATED)
async def post_invoice_to_fbr(
    invoice: InvoiceCreate,
    fbr_client: FBRClient = Depends(get_fbr_client_secure),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    client_id = fbr_client.client_id
    internal_invoice_no = invoice.internalInvoiceNo
    if not internal_invoice_no:
        raise HTTPException(
            status_code=400,
            detail="Internal invoice number is required"
        )
    _validate_invoice_products(db, client_id, invoice)
    raw_payload = invoice.model_dump(mode="json")
    seller_strn = raw_payload.get("sellerSTRN")
    buyer_strn = raw_payload.get("buyerSTRN")
    payload = raw_payload.copy()
    payload.pop("internalInvoiceNo", None)
    crud.normalize_invoice_numeric_values(payload)
    fbr_payload = copy.deepcopy(payload)
    fbr_payload.pop("sellerSTRN", None)
    fbr_payload.pop("buyerSTRN", None)
    for item in fbr_payload.get("items", []):
        item.pop("itemRate", None)
        item.pop("productId", None)
    existing = (
        db.query(models.Invoice)
        .filter(
            models.Invoice.client_id == client_id,
            models.Invoice.internal_invoice_no == internal_invoice_no
        )
        .first()
    )
    if existing:
        if existing.status == "posted":
            return {
                "status": "already_posted",
                "invoiceId": existing.id,
                "fbrInvoiceNumber": existing.fbrInvoiceNo,
            }
        if existing.status == "cancelled":
            raise HTTPException(
                status_code=409,
                detail="Cancelled invoices cannot be reposted",
            )
        if existing.status == "posting":
            raise HTTPException(
                status_code=409,
                detail="Invoice is already being processed",
            )
        buyer = crud.get_or_create_buyer(
            db,
            payload,
            client_id,
            current_user["id"]
        )
        existing.invoiceRefNo = payload.get("invoiceRefNo")
        existing.invoiceType = payload["invoiceType"]
        existing.invoiceDate = datetime.fromisoformat(
            payload["invoiceDate"]
        )
        existing.sellerNTNCNIC = payload["sellerNTNCNIC"]
        if seller_strn is not None:
            existing.sellerSTRN = seller_strn
        existing.sellerBusinessName = payload["sellerBusinessName"]
        existing.sellerProvince = payload["sellerProvince"]
        existing.sellerAddress = payload.get("sellerAddress")
        existing.buyerNTNCNIC = payload.get("buyerNTNCNIC")
        if buyer_strn is not None:
            existing.buyerSTRN = buyer_strn
        existing.buyerBusinessName = payload.get("buyerBusinessName")
        existing.buyerProvince = payload.get("buyerProvince")
        existing.buyerAddress = payload.get("buyerAddress")
        existing.buyerRegistrationType = payload.get(
            "buyerRegistrationType"
        )
        existing.scenarioId = payload.get("scenarioId")
        existing.status = "posting"
        existing.request_payload = payload
        existing.response_data = None
        existing.error_message = None
        existing.fbrInvoiceNo = None
        existing.buyer_id = (
            buyer.id if buyer else None
        )
        db.query(models.InvoiceItem).filter(
            models.InvoiceItem.invoice_id == existing.id
        ).delete(
            synchronize_session=False
        )
        for item in payload["items"]:
            db_item = models.InvoiceItem(
                invoice_id=existing.id,
                product_id=item.get("productId"),
                hsCode=item["hsCode"],
                productDescription=item["productDescription"],
                uom=item.get("uoM"),
                quantity=item["quantity"],
                rate=item["rate"],
                itemRate=item["itemRate"],
                valueSalesExcludingST=item[
                    "valueSalesExcludingST"
                ],
                salesTaxApplicable=item[
                    "salesTaxApplicable"
                ],
                furtherTax=item.get("furtherTax"),
                extraTax=crud.normalize_for_db(
                    item.get("extraTax")
                ),
                fedPayable=item.get("fedPayable"),
                discount=item.get("discount"),
                tax236HRate=item.get("tax236HRate"),
                tax236H=item.get("tax236H"),
                totalValues=item.get("totalValues"),
                fixedNotifiedValueOrRetailPrice=item.get(
                    "fixedNotifiedValueOrRetailPrice"
                ),
                salesTaxWithheldAtSource=item.get(
                    "salesTaxWithheldAtSource"
                ),
                sroScheduleNo=item.get(
                    "sroScheduleNo",
                    ""
                ),
                sroItemSerialNo=item.get(
                    "sroItemSerialNo",
                    ""
                ),
                saleType=item.get("saleType"),
            )
            db.add(db_item)
        db.commit()
        db.refresh(existing)
        db_invoice = existing
    else:
        db_invoice = crud.create_invoice(
            db=db,
            payload=payload,
            response_data=None,
            status="posting",
            client_id=client_id,
            internal_invoice_no=internal_invoice_no,
            user_id=current_user["id"],
        )
    is_sale_invoice = invoice.invoiceType.value == "Sale Invoice"
    if is_sale_invoice:
        try:
            locked_products, product_quantities = _lock_invoice_products(
                db, client_id, invoice
            )
        except ValueError as exc:
            db.rollback()
            db_invoice.status = "pending"
            db_invoice.error_message = str(exc)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            )
    else:
        locked_products, product_quantities = {}, {}
    if is_sale_invoice:
        for product_id, requested_quantity in product_quantities.items():
            product = locked_products[product_id]
            if product.stock_quantity < requested_quantity:
                available = product.stock_quantity
                db_invoice.status = "pending"
                db_invoice.error_message = (
                    f"Insufficient stock for {product.name}: "
                    f"{available} available, {requested_quantity} requested"
                )
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=db_invoice.error_message,
                )
    try:
        fbr_response = await fbr_client.post_invoice(
            fbr_payload
        )
        validation = fbr_response.get(
            "validationResponse",
            {}
        )
        business_status = validation.get("status")
        if business_status == "Invalid":
            db_invoice.status = "invalid"
            db_invoice.response_data = fbr_response
            db_invoice.error_message = validation.get(
                "error"
            )
            db.commit()
            return {
                "status": "invalid",
                "fbr_response": fbr_response,
            }
        extracted = extract_fbr_invoice_numbers(
            fbr_response
        )
        db_invoice.status = "posted"
        db_invoice.response_data = fbr_response
        db_invoice.fbrInvoiceNo = extracted[
            "invoiceNumber"
        ]
        db_invoice.error_message = None
        if (
            is_sale_invoice
            and product_quantities
            and not db_invoice.stock_deducted
        ):
            for product_id, quantity in product_quantities.items():
                locked_products[product_id].stock_quantity -= quantity
                db.add(
                    models.InventoryMovement(
                        client_id=client_id,
                        product_id=product_id,
                        movement_type="sale",
                        quantity=-quantity,
                        movement_date=db_invoice.invoiceDate.date(),
                        reference_type="invoice",
                        reference_id=db_invoice.id,
                        notes=f"Sale invoice {db_invoice.internal_invoice_no}",
                        created_by=current_user["id"],
                    )
                )
            db_invoice.stock_deducted = True
        db.commit()
        clear_cache(
            f"dashboard:{client_id}:"
        )
        clear_cache(
            f"reports:{client_id}:"
        )
        db.refresh(db_invoice)
        return {
            "status": "success",
            "fbr_response": fbr_response,
            "fbrInvoiceNumber": extracted[
                "invoiceNumber"
            ],
            "itemInvoiceNumbers": extracted[
                "itemInvoiceNumbers"
            ],
            "invoiceId": db_invoice.id,
        }
    except Exception as exc:
        db_invoice.status = "failed"
        db_invoice.error_message = str(exc)
        db.commit()
        raise HTTPException(
            status_code=502,
            detail=str(exc)
        )

@router.post("/draft", status_code=status.HTTP_201_CREATED)
def save_invoice_draft(
    invoice: InvoiceCreate,
    client_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    client = db.query(models.Client).filter(
        models.Client.id == client_id,
        models.Client.user_id == current_user["id"]
    ).first()
    if not client:
        raise HTTPException(
            status_code=404,
            detail="Client not found"
        )
    _validate_invoice_products(db, client.id, invoice)
    internal_invoice_no = invoice.internalInvoiceNo
    if not internal_invoice_no:
        raise HTTPException(
            status_code=400,
            detail="Internal invoice number is required"
        )
    payload = invoice.model_dump(mode="json")
    payload.pop("internalInvoiceNo", None)
    try:
        db_invoice = crud.save_invoice_draft(
            db=db,
            payload=payload,
            client_id=client.id,
            user_id=current_user["id"],
            internal_invoice_no=internal_invoice_no,
        )
        return {
            "status": "draft_saved",
            "invoiceId": db_invoice.id,
            "internalInvoiceNo": db_invoice.internal_invoice_no,
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

@router.put("/draft/{invoice_id}")
def update_invoice_draft(
    invoice_id: int,
    invoice: InvoiceCreate,
    client_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    client = db.query(models.Client).filter(
        models.Client.id == client_id,
        models.Client.user_id == current_user["id"]
    ).first()
    if not client:
        raise HTTPException(404, "Client not found")
    _validate_invoice_products(db, client.id, invoice)
    payload = invoice.model_dump(mode="json")
    try:
        crud.update_invoice_draft(
            db=db,
            invoice_id=invoice_id,
            payload=payload,
            client_id=client.id,
            user_id=current_user["id"],
        )
        clear_cache(f"dashboard:{client.id}:")
        clear_cache(f"reports:{client.id}:")
        return {
            "status": "updated"
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

@router.post("/validate", status_code=status.HTTP_200_OK)
async def validate_invoice_with_fbr(
    invoice: InvoiceCreate,
    fbr_client: FBRClient = Depends(get_fbr_client_secure),
    db: Session = Depends(get_db),
):
    _validate_invoice_products(db, fbr_client.client_id, invoice)
    payload = invoice.model_dump(mode="json")
    crud.normalize_invoice_numeric_values(payload)
    fbr_payload = payload.copy()
    for item in fbr_payload.get("items", []):
        item.pop("itemRate", None)
        item.pop("productId", None)
    try:
        fbr_response = await fbr_client.validate_invoice(fbr_payload)
        crud.create_invoice(
            db=db,
            payload=payload,
            response_data=fbr_response,
            status="validated",
            client_id=fbr_client.client_id,
        )
        return {
            "status": "valid",
            "fbrResponse": fbr_response,
        }
    except Exception as exc:
        crud.create_invoice(
            db=db,
            payload=payload,
            response_data=None,
            status="validation_failed",
            error_message=str(exc),
            client_id=fbr_client.client_id,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Validation failed: {str(exc)}",
        )

@router.get("/", response_model=List[InvoiceOut])
def list_invoices(
    skip: int = 0,
    limit: int = 50,
    status: Optional[str] = None,
    client_id: Optional[int] = None,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    month: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    query = db.query(models.Invoice).join(models.Client).filter(
        models.Client.user_id == current_user["id"]
    ).options(joinedload(models.Invoice.items), joinedload(models.Invoice.client))
    if client_id:
        query = query.filter(models.Invoice.client_id == client_id)
    if status:
        query = query.filter(models.Invoice.status == status)
    if month:
        year, month_part = map(int, month.split("-"))
        start_date = datetime(year, month_part, 1)
        end_date = datetime(year + (month_part // 12), (month_part % 12) + 1, 1)
        query = query.filter(
            models.Invoice.invoiceDate >= start_date,
            models.Invoice.invoiceDate < end_date,
        )
    if date_from:
        query = query.filter(models.Invoice.invoiceDate >= date_from)
    if date_to:
        query = query.filter(models.Invoice.invoiceDate <= date_to)
    return query.order_by(models.Invoice.invoiceDate.desc()).offset(skip).limit(limit).all()

@router.post("/import-excel")
async def import_excel(
    file: UploadFile = File(...),
):
    contents = await file.read()
    df = parse_excel(contents)
    invoices = build_invoice_payloads_from_excel(df)
    return {
        "invoices": invoices,
        "totals": calculate_invoice_totals(invoices),
    }

@router.post("/draft-excel")
def save_excel_drafts(
    invoices: List[Dict] = Body(...),
    client_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    client = db.query(models.Client).filter(
        models.Client.id == client_id,
        models.Client.user_id == current_user["id"],
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    results = []
    for inv in invoices:
        excel_id = inv.get("excelInvoiceId")
        try:
            if inv.get("validationStatus") != "valid":
                raise ValueError(
                    "Invoice must pass validation before it can be saved as a draft."
                )
            invoice_data = {
                key: value
                for key, value in inv.items()
                if key not in {"excelInvoiceId", "validationStatus"}
            }
            invoice = InvoiceCreate.model_validate(invoice_data)
            _validate_invoice_products(db, client.id, invoice)
            payload = invoice.model_dump(mode="json")
            internal_invoice_no = payload.pop("internalInvoiceNo")
            db_invoice = crud.save_invoice_draft(
                db=db,
                payload=payload,
                client_id=client.id,
                user_id=current_user["id"],
                internal_invoice_no=internal_invoice_no,
            )
            results.append({
                "excelInvoiceId": excel_id,
                "internalInvoiceNo": internal_invoice_no,
                "invoiceId": db_invoice.id,
                "status": "draft_saved",
            })
        except ValidationError as exc:
            results.append({
                "excelInvoiceId": excel_id,
                "status": "failed",
                "error": str(exc),
            })
        except HTTPException as exc:
            results.append({
                "excelInvoiceId": excel_id,
                "status": "failed",
                "error": str(exc.detail),
            })
        except ValueError as exc:
            results.append({
                "excelInvoiceId": excel_id,
                "status": "failed",
                "error": str(exc),
            })

    if any(result["status"] == "draft_saved" for result in results):
        clear_cache(f"dashboard:{client.id}:")
        clear_cache(f"reports:{client.id}:")
    return {"results": results}

@router.post("/preview-excel")
async def preview_excel(
    file: UploadFile = File(...),
):
    try:
        contents = await file.read()
        df = pd.read_excel(
            io.BytesIO(contents),
            dtype={
                "sellerNTNCNIC": str,
                "sellerSTRN": str,
                "buyerNTNCNIC": str,
                "buyerSTRN": str,
                "hsCode": str,
                "invoiceRefNo": str,
                "excelInvoiceId": str,
                "internalInvoiceNo": str,
            }
        )
        invoices = build_invoice_payloads_from_excel(df)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Excel parsing failed: {str(e)}")
    return {
        "totalInvoices": len(invoices),
        "totals": calculate_invoice_totals(invoices),
        "invoices": invoices
    }

@router.post("/validate-excel")
async def validate_excel(
    invoices: List[Dict] = Body(...),
    client_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    client = db.query(models.Client).filter(
        models.Client.id == client_id,
        models.Client.user_id == current_user["id"]
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    if not client.token:
        raise HTTPException(status_code=400, detail="Missing FBR token for client")
    fbr_client = FBRClient(token=client.token)

    async def validate_invoice(inv):
        excel_id = inv.get("excelInvoiceId")
        internal_invoice_no = inv.get("internalInvoiceNo")
        try:
            payload = {
                k: v for k, v in inv.items()
                if k not in {
                    "excelInvoiceId",
                    "internalInvoiceNo",
                    "validationStatus",
                }
            }
            crud.normalize_invoice_numeric_values(payload)
            fbr_payload = copy.deepcopy(payload)
            for item in fbr_payload.get("items", []):
                item.pop("itemRate", None)
                item.pop("productId", None)
            for attempt in range(2):
                try:
                    response = await asyncio.wait_for(
                        post_to_fbr(
                            url=f"{fbr_client.base_url}{fbr_client.validate_url}",
                            headers=fbr_client.headers,
                            payload=fbr_payload
                        ),
                        timeout=90
                    )
                    validation = response.get("validationResponse", {})
                    return {
                        "excelInvoiceId": excel_id,
                        "internalInvoiceNo": internal_invoice_no,
                        "status": "valid" if validation.get("status") == "Valid" else "invalid",
                        "response": response
                    }
                except Exception as e:
                    error_text = str(e)
                    try:
                        json_part = error_text.split(":", 1)[-1].strip()
                        parsed = json.loads(json_part.replace("'", '"'))
                        validation = parsed.get("validationResponse", {})
                        return {
                            "excelInvoiceId": excel_id,
                            "internalInvoiceNo": internal_invoice_no,
                            "status": "invalid",
                            "response": {
                                "validationResponse": validation
                            }
                        }
                    except (json.JSONDecodeError, AttributeError, TypeError):
                        pass
                    if "SUSPENDED" in error_text or "Runtime Error" in error_text:
                        return {
                            "excelInvoiceId": excel_id,
                            "internalInvoiceNo": internal_invoice_no,
                            "status": "pending",
                            "error": error_text
                        }
                    if attempt == 0:
                        await asyncio.sleep(1)
                        continue
                    return {
                        "excelInvoiceId": excel_id,
                        "internalInvoiceNo": internal_invoice_no,
                        "status": "invalid",
                        "error": error_text
                    }
        except Exception as exc:
            logger.exception(
                "Excel invoice validation preparation failed (excelInvoiceId=%s)",
                excel_id,
            )
            return {
                "excelInvoiceId": excel_id,
                "internalInvoiceNo": internal_invoice_no,
                "status": "invalid",
                "error": str(exc),
            }

    async def stream_validation_results():
        invoice_queue = asyncio.Queue()
        result_queue = asyncio.Queue()
        for invoice in invoices:
            invoice_queue.put_nowait(invoice)
        worker_count = min(EXCEL_VALIDATION_CONCURRENCY, len(invoices))

        async def worker():
            while True:
                invoice = await invoice_queue.get()
                try:
                    if invoice is None:
                        return
                    result = await validate_invoice(invoice)
                    await result_queue.put(result)
                except Exception as exc:
                    logger.exception(
                        "Excel invoice validation worker failed (excelInvoiceId=%s)",
                        invoice.get("excelInvoiceId"),
                    )
                    await result_queue.put({
                        "excelInvoiceId": invoice.get("excelInvoiceId"),
                        "internalInvoiceNo": invoice.get("internalInvoiceNo"),
                        "status": "invalid",
                        "error": str(exc),
                    })
                finally:
                    invoice_queue.task_done()

        workers = [
            asyncio.create_task(worker())
            for _ in range(worker_count)
        ]
        for _ in workers:
            invoice_queue.put_nowait(None)

        try:
            for _ in invoices:
                result = await result_queue.get()
                yield (
                    json.dumps(result, ensure_ascii=False, default=str)
                    + "\n"
                ).encode("utf-8")
        finally:
            for task in workers:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    return StreamingResponse(
        stream_validation_results(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )

@router.post("/submit-excel")
async def submit_excel(
    invoices: List[Dict] = Body(...),
    client_id: int = Query(...),
    current_user=Depends(get_current_user),
):
    init_db: Session = SessionLocal()
    try:
        client = (
            init_db.query(models.Client)
            .filter(
                models.Client.id == client_id,
                models.Client.user_id == current_user["id"],
            )
            .first()
        )
        if not client:
            raise HTTPException(
                status_code=404,
                detail="Client not found",
            )
        if not client.token and not TEST_MODE:
            raise HTTPException(
                status_code=400,
                detail="Missing FBR token for client",
            )
        token = client.token
    finally:
        init_db.close()
    semaphore = asyncio.Semaphore(SEM_LIMIT)
    async def submit_invoice(inv: Dict):
        async with semaphore:
            db: Session = SessionLocal()
            try:
                excel_id = inv.get(
                    "excelInvoiceId"
                )
                internal_invoice_no = inv.get(
                    "internalInvoiceNo"
                )
                if not internal_invoice_no:
                    return {
                        "excelInvoiceId": excel_id,
                        "status": "failed",
                        "message": (
                            "Missing internal invoice number"
                        ),
                    }
                payload = {
                    k: v
                    for k, v in inv.items()
                    if k not in [
                        "excelInvoiceId",
                        "internalInvoiceNo",
                        "validationStatus",
                    ]
                }
                crud.normalize_invoice_numeric_values(payload)
                existing = (
                    db.query(models.Invoice)
                    .filter(
                        models.Invoice.client_id
                        == client_id,
                        models.Invoice.internal_invoice_no
                        == internal_invoice_no,
                    )
                    .first()
                )
                if existing:
                    if existing.status == "posted":
                        return {
                            "excelInvoiceId": excel_id,
                            "status": "already_posted",
                            "irn": existing.fbrInvoiceNo,
                        }
                    if existing.status == "posting":
                        return {
                            "excelInvoiceId": excel_id,
                            "status": "processing",
                            "error": (
                                "Invoice already being processed"
                            ),
                        }
                    if existing.status == "failed":
                        existing.status = "posting"
                        existing.error_message = None
                        db.commit()
                        db.refresh(existing)
                        db_invoice = existing
                    else:
                        return {
                            "excelInvoiceId": excel_id,
                            "status": "error",
                            "error": (
                                f"Cannot process invoice "
                                f"with status "
                                f"{existing.status}"
                            ),
                        }
                else:
                    db_invoice = crud.create_invoice(
                        db=db,
                        payload=payload,
                        response_data=None,
                        status="posting",
                        error_message=None,
                        client_id=client_id,
                        internal_invoice_no=internal_invoice_no,
                        user_id=current_user["id"],
                    )
                    db.commit()
                    db.refresh(db_invoice)
                print("TEST_MODE =", TEST_MODE)
                if TEST_MODE:
                    await asyncio.sleep(1)
                    response = {
                        "validationResponse": {
                            "status": "Valid"
                        },
                        "invoiceNumber": (
                            f"TEST-{internal_invoice_no}"
                        ),
                    }
                else:
                    fbr_client = FBRClient(
                        token=token
                    )
                    response = await asyncio.wait_for(
                        post_to_fbr(
                            url=(
                                f"{fbr_client.base_url}"
                                f"{fbr_client.post_url}"
                            ),
                            headers=fbr_client.headers,
                            payload=payload,
                        ),
                        timeout=20,
                    )
                validation = response.get(
                    "validationResponse",
                    {},
                )
                business_status = validation.get(
                    "status"
                )
                if business_status == "Invalid":
                    db_invoice.status = "failed"
                    db_invoice.response_data = (
                        response
                    )
                    db_invoice.error_message = (
                        validation.get("error")
                    )
                    db.commit()
                    return {
                        "excelInvoiceId": excel_id,
                        "status": "invalid",
                        "error": validation.get(
                            "error"
                        ),
                        "response": response,
                    }
                if TEST_MODE:
                    extracted = {
                        "invoiceNumber": response.get(
                            "invoiceNumber"
                        )
                    }
                else:
                    extracted = (
                        extract_fbr_invoice_numbers(
                            response
                        )
                    )
                db_invoice.status = "posted"
                db_invoice.response_data = (
                    response
                )
                db_invoice.fbrInvoiceNo = (
                    extracted.get(
                        "invoiceNumber"
                    )
                )
                db_invoice.error_message = None
                db.commit()
                clear_cache(f"dashboard:{client_id}:")
                clear_cache(f"reports:{client_id}:")
                return {
                    "excelInvoiceId": excel_id,
                    "status": "success",
                    "irn": extracted.get(
                        "invoiceNumber"
                    ),
                    "response": response,
                }
            except Exception as e:
                db.rollback()
                try:
                    if "db_invoice" in locals():
                        db_invoice.status = "failed"
                        db_invoice.error_message = (
                            str(e)
                        )
                        db.commit()
                except Exception:
                    db.rollback()
                return {
                    "excelInvoiceId": inv.get(
                        "excelInvoiceId"
                    ),
                    "status": "failed",
                    "error": str(e),
                }
            finally:
                db.close()
    results = await asyncio.gather(
        *[
            submit_invoice(inv)
            for inv in invoices
        ]
    )
    return {
        "results": results
    }

@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice_detail(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    invoice = crud.get_invoice(db, invoice_id, current_user["id"])
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice

@router.post("/{invoice_id}/cancel", status_code=status.HTTP_200_OK)
def cancel_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    invoice = db.query(models.Invoice).join(models.Client).filter(
        models.Invoice.id == invoice_id,
        models.Client.user_id == current_user["id"]
    ).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice.status != "posted":
        raise HTTPException(
            status_code=400,
            detail="Only posted invoices can be cancelled"
        )
    if invoice.stock_deducted and invoice.invoiceType == "Sale Invoice":
        products_by_id = _lock_invoice_products_for_existing(
            db, invoice
        )
        if any(
            item.product_id is not None
            and item.product_id not in products_by_id
            for item in invoice.items
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product stock could not be restored for this invoice",
            )
        for item in invoice.items:
            if item.product_id is not None:
                products_by_id[item.product_id].stock_quantity += item.quantity
                db.add(
                    models.InventoryMovement(
                        client_id=invoice.client_id,
                        product_id=item.product_id,
                        movement_type="sale_reversal",
                        quantity=item.quantity,
                        movement_date=date.today(),
                        reference_type="invoice",
                        reference_id=invoice.id,
                        notes=f"Reversal of cancelled invoice {invoice.internal_invoice_no}",
                        created_by=current_user["id"],
                    )
                )
        invoice.stock_deducted = False
    invoice.status = "cancelled"
    db.commit()
    clear_cache(f"dashboard:{invoice.client_id}:")
    clear_cache(f"reports:{invoice.client_id}:")
    return {
        "success": True,
        "message": "Invoice cancelled successfully"
    }

@router.delete("/{invoice_id}", status_code=status.HTTP_200_OK)
def delete_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    invoice = db.query(models.Invoice).join(models.Client).filter(
        models.Invoice.id == invoice_id,
        models.Client.user_id == current_user["id"]
    ).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice.status == "posted":
        raise HTTPException(status_code=400, detail="Posted invoices cannot be deleted")
    allowed_status = [
        "failed",
        "invalid",
        "validation_failed",
        "pending",
        "draft",
        "cancelled",
    ]
    if invoice.status not in allowed_status:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete invoice with status '{invoice.status}'"
        )
    db.delete(invoice)
    db.commit()
    clear_cache(f"dashboard:{invoice.client_id}:")
    clear_cache(f"reports:{invoice.client_id}:")
    return {
        "success": True,
        "message": "Invoice deleted successfully"
    }