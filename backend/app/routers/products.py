from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import List, Optional
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models, schemas
from app.database import get_db
from app.dependencies.auth_dependency import get_current_user

router = APIRouter(prefix="/products", tags=["products"])
REPORT_TIMEZONE = timezone(timedelta(hours=5))

def get_owned_client(db: Session, client_id: int, user_id: int):
    client = db.query(models.Client).filter(
        models.Client.id == client_id,
        models.Client.user_id == user_id,
    ).first()
    if not client:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Client not found",
        )
    return client


def get_owned_product(
    db: Session,
    product_id: int,
    client_id: int,
    user_id: int,
    *,
    lock: bool = False,
):
    query = (
        db.query(models.Product)
        .join(models.Client)
        .filter(
            models.Product.id == product_id,
            models.Product.client_id == client_id,
            models.Client.user_id == user_id,
        )
    )
    if lock:
        query = query.with_for_update()
    product = query.first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )
    return product


@router.get("/", response_model=List[schemas.ProductOut])
def list_products(
    client_id: int,
    search: Optional[str] = Query(None, max_length=150),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    get_owned_client(db, client_id, current_user["id"])
    query = db.query(models.Product).filter(
        models.Product.client_id == client_id
    )
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(models.Product.name.ilike(term))
    return query.order_by(func.lower(models.Product.name)).all()


def _format_stock_quantity(value):
    formatted = f"{Decimal(str(value or 0)):,.4f}"
    return formatted.rstrip("0").rstrip(".") or "0"


@router.get("/stock-position/pdf")
def download_stock_position_pdf(
    client_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    get_owned_client(db, client_id, current_user["id"])
    products = (
        db.query(models.Product)
        .filter(models.Product.client_id == client_id)
        .order_by(func.lower(models.Product.name))
        .all()
    )
    production_totals = {
        product.id: {"produced": Decimal("0"), "consumed": Decimal("0")}
        for product in products
    }
    movement_totals = (
        db.query(
            models.InventoryMovement.product_id,
            models.InventoryMovement.movement_type,
            func.sum(models.InventoryMovement.quantity),
        )
        .filter(
            models.InventoryMovement.client_id == client_id,
            models.InventoryMovement.movement_type.in_(
                ["production_output", "production_consumption"]
            ),
        )
        .group_by(
            models.InventoryMovement.product_id,
            models.InventoryMovement.movement_type,
        )
        .all()
    )
    for product_id, movement_type, quantity in movement_totals:
        totals = production_totals.get(product_id)
        if totals is None:
            continue
        quantity = Decimal(str(quantity or 0))
        if movement_type == "production_output":
            totals["produced"] += quantity
        else:
            totals["consumed"] += abs(quantity)

    generated_on = datetime.now(timezone.utc).astimezone(REPORT_TIMEZONE).date()
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="Stock Position Report",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "StockPositionTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#146e98"),
        alignment=TA_LEFT,
        spaceAfter=2 * mm,
    )
    meta_style = ParagraphStyle(
        "StockPositionMeta",
        parent=styles["Normal"],
        fontSize=8,
        textColor=colors.HexColor("#64748b"),
        spaceAfter=5 * mm,
    )
    header_style = ParagraphStyle(
        "StockPositionHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.white,
    )
    cell_style = ParagraphStyle(
        "StockPositionCell",
        parent=styles["BodyText"],
        fontSize=8,
        leading=10,
    )
    story = [
        Paragraph("Stock Position Report", title_style),
        Paragraph(
            f"Generated {generated_on.strftime('%d %b %Y')} - {len(products)} products"
            " - Production totals are cumulative; closing stock includes all movements",
            meta_style,
        ),
    ]
    if products:
        headers = (
            "Product / invoice description",
            "HS Code",
            "Type",
            "Unit",
            "Opening stock",
            "Produced (all-time)",
            "Consumed (all-time)",
            "Closing stock",
        )
        rows = [[Paragraph(escape(header), header_style) for header in headers]]
        product_type_labels = {
            "finished_good": "Finished good",
            "raw_material": "Raw material",
        }
        for product in products:
            product_type = product_type_labels.get(
                product.product_type,
                str(product.product_type or "").replace("_", " ").title(),
            )
            rows.append([
                Paragraph(escape(str(product.name or "")), cell_style),
                Paragraph(escape(str(product.hs_code or "-")), cell_style),
                Paragraph(escape(product_type or "-"), cell_style),
                Paragraph(escape(str(product.uom or "unit")), cell_style),
                _format_stock_quantity(product.opening_stock_quantity),
                _format_stock_quantity(production_totals[product.id]["produced"]),
                _format_stock_quantity(production_totals[product.id]["consumed"]),
                _format_stock_quantity(product.stock_quantity),
            ])
        table = LongTable(
            rows,
            colWidths=[76 * mm, 22 * mm, 28 * mm, 15 * mm, 34 * mm, 34 * mm, 34 * mm, 34 * mm],
            repeatRows=1,
            hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#146e98")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#dce8f1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7fbfe")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (4, 1), (-1, -1), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(table)
    else:
        story.append(Paragraph("No products found.", styles["Normal"]))
    document.build(story)
    return StreamingResponse(
        BytesIO(buffer.getvalue()),
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="stock_position_{generated_on.isoformat()}.pdf"'
            )
        },
    )


@router.post(
    "/",
    response_model=schemas.ProductOut,
    status_code=status.HTTP_201_CREATED,
)
def create_product(
    payload: schemas.ProductCreate,
    client_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    get_owned_client(db, client_id, current_user["id"])
    name = payload.name.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Product name is required",
        )
    uom = payload.uom.strip()
    if not uom:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unit of measure is required",
        )
    duplicate = db.query(models.Product.id).filter(
        models.Product.client_id == client_id,
        func.lower(models.Product.name) == name.lower(),
    ).first()
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A product with this name already exists",
        )
    product = models.Product(
        client_id=client_id,
        name=name,
        hs_code=payload.hs_code.strip() if payload.hs_code else None,
        product_type=payload.product_type,
        uom=uom,
        opening_stock_quantity=payload.stock_quantity,
        stock_quantity=payload.stock_quantity,
    )
    db.add(product)
    db.flush()
    if payload.stock_quantity > 0:
        db.add(
            models.InventoryMovement(
                client_id=client_id,
                product_id=product.id,
                movement_type="opening_balance",
                quantity=payload.stock_quantity,
                notes="Opening stock entered when product was created",
                created_by=current_user["id"],
            )
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A product with this name already exists",
        )
    db.refresh(product)
    return product


@router.put("/{product_id}", response_model=schemas.ProductOut)
def update_product(
    product_id: int,
    payload: schemas.ProductUpdate,
    client_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    product = get_owned_product(
        db, product_id, client_id, current_user["id"], lock=True
    )
    updates = payload.model_dump(exclude_unset=True)
    required_values = ("name", "stock_quantity", "product_type", "uom")
    if any(field in updates and updates[field] is None for field in required_values):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Name, type, unit, and stock cannot be null",
        )
    if "name" in updates:
        updates["name"] = updates["name"].strip()
        if not updates["name"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Product name cannot be empty",
            )
        duplicate = db.query(models.Product.id).filter(
            models.Product.client_id == client_id,
            models.Product.id != product_id,
            func.lower(models.Product.name) == updates["name"].lower(),
        ).first()
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A product with this name already exists",
            )
    if updates.get("hs_code") is not None:
        updates["hs_code"] = updates["hs_code"].strip() or None
    if updates.get("uom") is not None:
        updates["uom"] = updates["uom"].strip()
        if not updates["uom"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Unit of measure is required",
            )
    if (
        "product_type" in updates
        and updates["product_type"] != product.product_type
    ):
        has_invoice_items = db.query(models.InvoiceItem.id).filter(
            models.InvoiceItem.product_id == product_id
        ).first()
        is_bom_output = db.query(models.ProductBOM.id).filter(
            models.ProductBOM.finished_product_id == product_id
        ).first()
        is_bom_component = db.query(models.ProductBOMComponent.id).filter(
            models.ProductBOMComponent.component_product_id == product_id
        ).first()
        is_production_output = db.query(models.ProductionOrder.id).filter(
            models.ProductionOrder.finished_product_id == product_id
        ).first()
        is_production_component = db.query(models.ProductionOrderComponent.id).filter(
            models.ProductionOrderComponent.component_product_id == product_id
        ).first()
        if (
            (has_invoice_items and updates["product_type"] != "finished_good")
            or (is_bom_output and updates["product_type"] != "finished_good")
            or (
                is_bom_component
                and updates["product_type"] != "raw_material"
            )
            or (
                is_production_output
                and updates["product_type"] != "finished_good"
            )
            or (
                is_production_component
                and updates["product_type"] != "raw_material"
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product type cannot conflict with its saved BOMs or production history",
            )
    stock_delta = Decimal("0")
    if "stock_quantity" in updates:
        stock_delta = updates["stock_quantity"] - product.stock_quantity
    for field, value in updates.items():
        setattr(product, field, value)
    if stock_delta:
        db.add(
            models.InventoryMovement(
                client_id=client_id,
                product_id=product.id,
                movement_type="adjustment",
                quantity=stock_delta,
                notes="Stock balance adjusted from the product catalog",
                created_by=current_user["id"],
            )
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A product with this name already exists",
        )
    db.refresh(product)
    return product


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(
    product_id: int,
    client_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    product = get_owned_product(
        db, product_id, client_id, current_user["id"], lock=True
    )
    has_invoice_items = db.query(models.InvoiceItem.id).filter(
        models.InvoiceItem.product_id == product_id
    ).first()
    if has_invoice_items:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This product is used by invoices and cannot be deleted",
        )
    has_purchase_history = db.query(models.PurchaseReceiptItem.id).filter(
        models.PurchaseReceiptItem.product_id == product_id
    ).first()
    has_production_usage = db.query(models.ProductionOrder.id).filter(
        models.ProductionOrder.finished_product_id == product_id
    ).first() or db.query(models.ProductionOrderComponent.id).filter(
        models.ProductionOrderComponent.component_product_id == product_id
    ).first()
    if has_purchase_history or has_production_usage:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This product has purchase or production history and cannot be deleted",
        )
    if product.stock_quantity != 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This product has stock remaining and cannot be deleted",
        )
    is_bom_component = db.query(models.ProductBOMComponent.id).filter(
        models.ProductBOMComponent.component_product_id == product_id
    ).first()
    if is_bom_component:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This product is used in another product's BOM; remove it from that BOM before deleting it",
        )

    product_bom_ids = [
        bom_id
        for (bom_id,) in db.query(models.ProductBOM.id).filter(
            models.ProductBOM.finished_product_id == product_id
        ).all()
    ]
    if product_bom_ids:
        db.query(models.ProductBOMComponent).filter(
            models.ProductBOMComponent.bom_id.in_(product_bom_ids)
        ).delete(synchronize_session=False)
        db.query(models.ProductBOM).filter(
            models.ProductBOM.id.in_(product_bom_ids)
        ).delete(synchronize_session=False)
    db.query(models.InventoryMovement).filter(
        models.InventoryMovement.client_id == client_id,
        models.InventoryMovement.product_id == product_id,
    ).delete(synchronize_session=False)
    db.delete(product)
    db.commit()
