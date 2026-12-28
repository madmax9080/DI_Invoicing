from io import BytesIO
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image,
    KeepTogether,
)
from xml.sax.saxutils import escape

def generate_invoice_pdf_rl(data: dict) -> bytes:
    def fmt_money(value):
        try:
            return f"{float(value):,.2f}"
        except (TypeError, ValueError):
            return "0.00"
    def fmt_number(value):
        try:
            number = float(value)
            if number.is_integer():
                return f"{int(number):,}"
            return f"{number:,.2f}"
        except (TypeError, ValueError):
            return "0"
    def has_value(value):
        """
        Determines whether a value is meaningful for deciding
        whether an entire table column should be displayed.
        0, 0.0, "0", "0.00", None and "" are treated as empty.
        Non-numeric text is considered meaningful.
        """
        if value is None:
            return False
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return False
            try:
                number = float(value.replace(",", ""))
                return number != 0
            except ValueError:
                # Non-numeric text is meaningful.
                return True
        try:
            return float(value) != 0
        except (TypeError, ValueError):
            return bool(value)
    def fit_size_keep_ratio(img_src, max_w, max_h):
        iw, ih = ImageReader(img_src).getSize()
        scale = min(
            max_w / float(iw),
            max_h / float(ih)
        )
        return (
            iw * scale,
            ih * scale
        )
    buffer = BytesIO()

    def draw_draft_watermark(canvas, center_x, center_y):
        canvas.saveState()
        canvas.setFillAlpha(0.12)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.setFont("Helvetica-Bold", 64)
        canvas.translate(center_x, center_y)
        canvas.rotate(35)
        canvas.drawCentredString(0, 0, "DRAFT COPY")
        canvas.restoreState()

    class InvoiceTable(Table):
        def drawOn(self, canvas, x, y, _sW=0):
            aligned_x = self._hAlignAdjust(x, _sW)
            parent_origin = getattr(
                canvas,
                "_invoice_table_origin",
                (0, 0),
            )
            canvas._invoice_table_origin = (
                parent_origin[0] + aligned_x,
                parent_origin[1] + y,
            )
            try:
                super().drawOn(canvas, x, y, _sW)
            finally:
                canvas._invoice_table_origin = parent_origin

        def _drawBkgrnd(self):
            super()._drawBkgrnd()
            if (
                not data.get("is_draft")
                or not self._bkgrndcmds
                or self._width < 100
                or self._height < 20
            ):
                return
            canvas = self.canv
            origin_x, origin_y = getattr(
                canvas,
                "_invoice_table_origin",
                (0, 0),
            )
            canvas.saveState()
            clip = canvas.beginPath()
            clip.rect(0, 0, self._width, self._height)
            canvas.clipPath(clip, stroke=0)
            draw_draft_watermark(
                canvas,
                A4[0] / 2 - origin_x,
                A4[1] / 2 - origin_y,
            )
            canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
    )
    w = doc.width
    brand = colors.HexColor("#0F8262")
    brand_dark = colors.HexColor("#08795F")
    text = colors.HexColor("#243342")
    muted = colors.HexColor("#637381")
    border = colors.HexColor("#d8e2e8")
    header_bg = colors.HexColor("#f1f7f5")
    summary_bg = colors.HexColor("#f5f8f7")
    row_alt_bg = colors.HexColor("#f7faf9")
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=17.5,
        leading=20.0,
        textColor=brand_dark,
        alignment=TA_LEFT,
        spaceBefore=0,
        spaceAfter=0,
    )
    meta_style = ParagraphStyle(
        "Meta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.6,
        leading=11.0,
        textColor=muted,
        alignment=TA_LEFT,
        spaceBefore=0,
        spaceAfter=0,
    )
    invoice_heading_style = ParagraphStyle(
        "InvoiceHeading",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=15.0,
        leading=17.0,
        textColor=brand_dark,
        alignment=TA_LEFT,
        spaceBefore=0,
        spaceAfter=0,
    )
    block_heading_style = ParagraphStyle(
        "BlockHeading",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.2,
        leading=11.0,
        textColor=brand_dark,
        alignment=TA_LEFT,
        spaceBefore=0,
        spaceAfter=0,
    )
    block_text_style = ParagraphStyle(
        "BlockText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.0,
        leading=13.0,
        textColor=text,
        alignment=TA_LEFT,
        splitLongWords=True,
    )
    cell_style = ParagraphStyle(
        "Cell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.6,
        leading=9.4,
        textColor=text,
        alignment=TA_LEFT,
        splitLongWords=True,
    )
    cell_center_style = ParagraphStyle(
        "CellCenter",
        parent=cell_style,
        alignment=TA_CENTER,
    )
    cell_right_style = ParagraphStyle(
        "CellRight",
        parent=cell_style,
        alignment=TA_RIGHT,
    )
    elements = []
    # =========================================================
    # SELLER HEADER
    # =========================================================
    seller_address = "<br/>".join(
        escape(line)
        for line in str(data["seller_address"] or "").splitlines()
    )
    seller_meta = (
        f"{seller_address}<br/>"
        f"<b>NTN/CNIC: {data['seller_ntn']}</b>"
    )
    if data.get("seller_strn"):
        seller_meta += (
            f"<br/><b>STRN: {data['seller_strn']}</b>"
        )
    seller_meta += (
        f"<br/><b>Province: {data['province']}</b>"
    )
    left_header = InvoiceTable(
        [
            [
                Paragraph(
                    data["seller_name"],
                    title_style
                )
            ],
            [
                Paragraph(
                    seller_meta,
                    meta_style
                )
            ],
        ],
        colWidths=[w * 0.78],
    )
    left_header.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (0, 0), 2.5),
        ])
    )
    # =========================================================
    # QR CODE
    # =========================================================
    if data.get("is_draft"):
        qr_w = 58
        qr_content = InvoiceTable(
            [
                [
                    Paragraph(
                        "QR CODE",
                        ParagraphStyle(
                            "DraftQrPlaceholderTitle",
                            parent=styles["Normal"],
                            fontName="Helvetica-Bold",
                            fontSize=6.5,
                            leading=7.5,
                            textColor=colors.white,
                            alignment=TA_CENTER,
                            spaceBefore=0,
                            spaceAfter=0,
                        ),
                    )
                ],
                [
                    Paragraph(
                        "Available after<br/>submission",
                        ParagraphStyle(
                            "DraftQrPlaceholderMessage",
                            parent=styles["Normal"],
                            fontName="Helvetica",
                            fontSize=6.2,
                            leading=7.2,
                            textColor=muted,
                            alignment=TA_CENTER,
                            spaceBefore=0,
                            spaceAfter=0,
                        ),
                    )
                ],
            ],
            colWidths=[qr_w],
        )
        qr_content.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), brand),
                ("BACKGROUND", (0, 1), (-1, 1), header_bg),
                ("BOX", (0, 0), (-1, -1), 0.6, border),
                ("LINEBELOW", (0, 0), (-1, 0), 0.4, border),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ])
        )
    else:
        qr_w, qr_h = fit_size_keep_ratio(
            data["qr"],
            max_w=58,
            max_h=58,
        )
        qr_content = Image(
            data["qr"],
            width=qr_w,
            height=qr_h,
        )
    logo_w, logo_h = fit_size_keep_ratio(
        data["logo"],
        max_w=16 * mm,
        max_h=15 * mm,
    )
    logo_img = Image(
        data["logo"],
        width=logo_w,
        height=logo_h,
    )
    qr_and_logo = InvoiceTable(
        [[logo_img, qr_content]],
        colWidths=[
            logo_w + 2 * mm,
            qr_w,
        ],
    )
    qr_and_logo.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    header = InvoiceTable(
        [
            [
                left_header,
                qr_and_logo,
            ]
        ],
        colWidths=[
            w * 0.78,
            w * 0.22,
        ],
    )
    header.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            # Seller side
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            # QR side
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    elements.append(header)
    elements.append(Spacer(1, 10))
    # =========================================================
    # INVOICE HEADING
    # =========================================================
    heading_tbl = InvoiceTable(
        [
            [
                Paragraph(
                    "SALES TAX INVOICE",
                    invoice_heading_style
                )
            ]
        ],
        colWidths=[w],
    )
    heading_tbl.setStyle(
        TableStyle([
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    elements.append(heading_tbl)
    elements.append(Spacer(1, 5))
    line_tbl = InvoiceTable(
        [[""]],
        colWidths=[w],
        rowHeights=[1.6],
    )
    line_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), brand),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    elements.append(line_tbl)
    elements.append(Spacer(1, 14))
    # =========================================================
    # BUYER / INVOICE INFORMATION
    # =========================================================
    buyer_text = (
        f"<b>NAME:</b> {data['buyer_name']}<br/>"
        f"<b>ADDRESS:</b> {data['buyer_address']}<br/>"
        f"<b>NTN/CNIC:</b> {data['buyer_ntn']}"
    )
    if data.get("buyer_strn"):
        buyer_text += (
            f"<br/><b>STRN:</b> {data['buyer_strn']}"
        )
    inv_text = (
        f"<b>FBR Inv No.:</b>&nbsp;{data.get('fbr_invoice_no') or '-'}<br/>"
        f"<b>Inv. No.:</b>&nbsp;{data.get('internal_invoice_no') or '-'}<br/>"
        f"<b>Date:</b> {data['date']}<br/>"
        f"<b>Sale Type:</b> {data['sale_type']}"
    )
    panel_gap = 6 * mm
    panel_width = (w - panel_gap) / 2
    invoice_content_width = panel_width * 2 + panel_gap
    panel_content_width = panel_width - 20
    buyer_block = InvoiceTable(
        [
            [
                Paragraph(
                    "BUYER DETAIL",
                    block_heading_style
                )
            ],
            [
                Spacer(1, 3)
            ],
            [
                Paragraph(
                    buyer_text,
                    block_text_style
                )
            ],
        ],
        colWidths=[panel_content_width],
    )
    buyer_block.setStyle(
        TableStyle([
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, border),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    inv_block = InvoiceTable(
        [
            [
                Paragraph(
                    "INVOICE DETAIL",
                    block_heading_style
                )
            ],
            [
                Spacer(1, 3)
            ],
            [
                Paragraph(
                    inv_text,
                    block_text_style
                )
            ],
        ],
        colWidths=[panel_content_width],
    )
    inv_block.setStyle(
        TableStyle([
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, border),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    info = InvoiceTable(
        [
            [
                buyer_block,
                "",
                inv_block,
            ]
        ],
        colWidths=[
            panel_width,
            panel_gap,
            panel_width,
        ],
    )
    info.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), header_bg),
            ("BACKGROUND", (2, 0), (2, 0), header_bg),
            ("BOX", (0, 0), (0, 0), 0.6, border),
            ("BOX", (2, 0), (2, 0), 0.6, border),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            ("ALIGN", (2, 0), (2, 0), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("LEFTPADDING", (0, 0), (0, 0), 10),
            ("RIGHTPADDING", (0, 0), (0, 0), 10),
            ("TOPPADDING", (0, 0), (0, 0), 8),
            ("BOTTOMPADDING", (0, 0), (0, 0), 8),
            ("LEFTPADDING", (2, 0), (2, 0), 10),
            ("RIGHTPADDING", (2, 0), (2, 0), 10),
            ("TOPPADDING", (2, 0), (2, 0), 8),
            ("BOTTOMPADDING", (2, 0), (2, 0), 8),
        ])
    )
    elements.append(info)
    elements.append(Spacer(1, 16))
    # =========================================================
    # DYNAMIC ITEM TABLE
    # =========================================================
    columns = [
        {
            "key": "hs_code",
            "header": "HS Code",
            "formatter": lambda item: str(
                item.get("hs_code", "")
            ),
            "style": cell_style,
            "width": 0.09,
        },
        {
            "key": "description",
            "header": "Description",
            "formatter": lambda item: str(
                item.get("description", "")
            ),
            "style": cell_style,
            "width": 0.17,
        },
        {
            "key": "sale_type",
            "header": "Sale Type",
            "formatter": lambda item: str(
                item.get("sale_type", "")
            ),
            "style": cell_style,
            "width": 0.17,
        },
        {
            "key": "uom",
            "header": "Unit",
            "formatter": lambda item: (
                "No."
                if str(item.get("uom", "")).strip().casefold()
                == "numbers, pieces, units"
                else str(item.get("uom", ""))
            ),
            "style": cell_center_style,
            "width": 0.06,
        },
        {
            "key": "quantity",
            "header": "Qty",
            "formatter": lambda item: fmt_number(
                item.get("quantity", 0)
            ),
            "style": cell_right_style,
            "width": 0.06,
        },
        {
            "key": "item_rate",
            "header": "Rate",
            "formatter": lambda item: fmt_money(
                item.get("item_rate", 0)
            ),
            "style": cell_right_style,
            "width": 0.08,
        },
        {
            "key": "value_excl",
            "header": "Value Exc. S.Tax",
            "formatter": lambda item: fmt_money(
                item.get("value_excl", 0)
            ),
            "style": cell_right_style,
            "width": 0.14,
        },
        {
            "key": "sales_tax",
            "header": "Sales Tax",
            "formatter": lambda item: fmt_money(
                item.get("sales_tax", 0)
            ),
            "style": cell_right_style,
            "width": 0.11,
        },
        {
            "key": "sro",
            "header": "SRO",
            "formatter": lambda item: str(
                item.get("sro", "")
            ),
            "style": cell_style,
            "width": 0.07,
        },
        {
            "key": "sro_item",
            "header": "SRO Item",
            "formatter": lambda item: str(
                item.get("sro_item", "")
            ),
            "style": cell_style,
            "width": 0.08,
        },
        {
            "key": "retail_price",
            "header": "Retail Price",
            "formatter": lambda item: (
                fmt_money(item.get("retail_price"))
                if has_value(item.get("retail_price"))
                else ""
            ),
            "style": cell_right_style,
            "width": 0.09,
        },
    ]
    # ---------------------------------------------------------
    # Determine visible columns.
    # A column remains visible if AT LEAST ONE item has
    # a meaningful value in that field.
    # ---------------------------------------------------------
    visible_columns = []
    for column in columns:
        key = column["key"]
        column_has_value = any(
            has_value(item.get(key))
            for item in data["items"]
        )
        if column_has_value or key == "sales_tax":
            visible_columns.append(column)
    # ---------------------------------------------------------
    # Safety fallback.
    # This should practically never happen because Sales Value
    # should exist, but it prevents creation of an empty table.
    # ---------------------------------------------------------
    if not visible_columns:
        visible_columns = [
            next(
                column
                for column in columns
                if column["key"] == "value_excl"
            )
        ]
    # ---------------------------------------------------------
    # Table header
    # ---------------------------------------------------------
    sales_tax_header_style = ParagraphStyle(
        "SalesTaxHeader",
        parent=cell_right_style,
        fontName="Helvetica-Bold",
        fontSize=7.0,
        leading=8.2,
        textColor=colors.white,
        alignment=TA_CENTER,
    )
    table_data = [
        [
            (
                Paragraph(
                    "Sales Tax<br/>@ 18.00%",
                    sales_tax_header_style,
                )
                if column["key"] == "sales_tax"
                else column["header"]
            )
            for column in visible_columns
        ]
    ]
    # ---------------------------------------------------------
    # Table rows
    # ---------------------------------------------------------
    for item in data["items"]:
        row = []
        for column in visible_columns:
            value = column["formatter"](item)
            row.append(
                Paragraph(
                    value,
                    column["style"]
                )
            )
        table_data.append(row)
    totals_row = []
    total_style = ParagraphStyle(
        "ItemTotal",
        parent=cell_right_style,
        fontName="Helvetica-Bold",
    )
    quantity_index = next(
        (
            index
            for index, column in enumerate(visible_columns)
            if column["key"] == "quantity"
        ),
        None,
    )
    for column in visible_columns:
        key = column["key"]
        if key in ("quantity", "value_excl", "sales_tax"):
            total = sum(
                float(
                    str(item.get(key, 0) or 0).replace(",", "")
                )
                for item in data["items"]
            )
            formatted_total = (
                fmt_number(total)
                if key == "quantity"
                else fmt_money(total)
            )
            totals_row.append(
                Paragraph(
                    formatted_total,
                    total_style,
                )
            )
        else:
            totals_row.append("")
    table_data.append(totals_row)
    total_label_index = (
        quantity_index - 1
        if quantity_index is not None and quantity_index > 0
        else None
    )
    if total_label_index is not None:
        totals_row[total_label_index] = Paragraph(
            "Total:",
            ParagraphStyle(
                "ItemTotalLabel",
                parent=cell_style,
                fontName="Helvetica-Bold",
                alignment=TA_LEFT,
            ),
        )
    # ---------------------------------------------------------
    # Dynamic column widths.
    # Original widths are used as relative weights.
    # Remaining columns are automatically expanded to fill
    # the complete available table width.
    # ---------------------------------------------------------
    total_width_weight = sum(
        column["width"]
        for column in visible_columns
    )
    col_widths = [
        invoice_content_width * column["width"] / total_width_weight
        for column in visible_columns
    ]
    # ---------------------------------------------------------
    # Create item table
    # ---------------------------------------------------------
    items = InvoiceTable(
        table_data,
        repeatRows=1,
        colWidths=col_widths,
        hAlign="CENTER",
    )
    # ---------------------------------------------------------
    # Base table styling
    # ---------------------------------------------------------
    table_style = [
        (
            "BACKGROUND",
            (0, 0),
            (-1, 0),
            brand_dark
        ),
        (
            "TEXTCOLOR",
            (0, 0),
            (-1, 0),
            colors.white
        ),
        (
            "FONTNAME",
            (0, 0),
            (-1, 0),
            "Helvetica-Bold"
        ),
        (
            "FONTSIZE",
            (0, 0),
            (-1, 0),
            7.0
        ),
        (
            "FONTNAME",
            (0, 1),
            (-1, -1),
            "Helvetica"
        ),
        (
            "FONTSIZE",
            (0, 1),
            (-1, -1),
            7.8
        ),
        (
            "LINEBELOW",
            (0, 0),
            (-1, 0),
            0.8,
            brand_dark
        ),
        (
            "BACKGROUND",
            (0, -1),
            (-1, -1),
            summary_bg
        ),
        (
            "LINEABOVE",
            (0, -1),
            (-1, -1),
            1.0,
            brand
        ),
        (
            "FONTNAME",
            (0, -1),
            (-1, -1),
            "Helvetica-Bold"
        ),
        (
            "BOX",
            (0, 0),
            (-1, -1),
            0.6,
            border
        ),
        (
            "VALIGN",
            (0, 0),
            (-1, -1),
            "MIDDLE"
        ),
        (
            "LEFTPADDING",
            (0, 0),
            (-1, -1),
            4
        ),
        (
            "RIGHTPADDING",
            (0, 0),
            (-1, -1),
            4
        ),
        (
            "TOPPADDING",
            (0, 0),
            (-1, -1),
            4
        ),
        (
            "BOTTOMPADDING",
            (0, 0),
            (-1, -1),
            4
        ),
    ]
    if data["items"]:
        table_style.append(
            (
                "ROWBACKGROUNDS",
                (0, 1),
                (-1, -2),
                [colors.white, row_alt_bg],
            )
        )
        table_style.append(
            (
                "LINEBELOW",
                (0, 1),
                (-1, -2),
                0.35,
                border,
            )
        )
    # ---------------------------------------------------------
    # Dynamic alignment.
    # Since columns can disappear, we cannot use fixed indexes
    # like (5, 1), (6, 1), etc.
    # ---------------------------------------------------------
    for index, column in enumerate(visible_columns):
        key = column["key"]
        if key in (
            "hs_code",
            "uom",
        ):
            table_style.append(
                (
                    "ALIGN",
                    (index, 0),
                    (index, -1),
                    "CENTER"
                )
            )
        elif key in (
            "quantity",
            "item_rate",
            "retail_price",
            "sales_tax",
            "value_excl",
        ):
            table_style.append(
                (
                    "ALIGN",
                    (index, 0),
                    (index, -1),
                    "RIGHT"
                )
            )
        else:
            table_style.append(
                (
                    "ALIGN",
                    (index, 0),
                    (index, -1),
                    "LEFT"
                )
            )
    table_style.append(
        (
            "ALIGN",
            (0, 0),
            (-1, 0),
            "CENTER",
        )
    )
    items.setStyle(
        TableStyle(table_style)
    )
    elements.append(items)
    elements.append(Spacer(1, 10))
    # =========================================================
    # SUMMARY
    # =========================================================
    summary_rows = []
    is_third_schedule_invoice = bool(data["items"]) and all(
        "3rd schedule" in str(item.get("sale_type", "")).lower()
        for item in data["items"]
    )
    value_excl_total = sum(
        float(str(item.get("value_excl", 0) or 0).replace(",", ""))
        for item in data["items"]
    )
    if is_third_schedule_invoice:
        retail_price_total = sum(
            float(str(item.get("retail_price", 0) or 0).replace(",", ""))
            for item in data["items"]
        )
        summary_rows.extend([
            [
                "Retail Price",
                fmt_money(retail_price_total),
            ],
            [
                "S.Tax Payable",
                fmt_money(data.get("sales_tax", 0)),
            ],
            [
                "Total Value Incl. of S.Tax",
                fmt_money(retail_price_total + float(data.get("sales_tax", 0))),
            ],
            [
                "Less Discount 10%",
                f"{fmt_money(data.get('discount', 0))}",
            ],
        ])
    else:
        summary_rows.append([
            "Value Excl. S.Tax",
            fmt_money(value_excl_total),
        ])
        if float(data.get("sales_tax", 0)) > 0:
            summary_rows.append([
                "Sales Tax Payable",
                fmt_money(data["sales_tax"]),
            ])
    if float(data.get("further_tax", 0)) > 0:
        summary_rows.append([
            "Further Tax",
            fmt_money(data["further_tax"]),
        ])
    if float(data.get("extra_tax", 0)) > 0:
        summary_rows.append([
            "Extra Tax",
            fmt_money(data["extra_tax"]),
        ])
    if float(data.get("fed", 0)) > 0:
        summary_rows.append([
            "FED",
            fmt_money(data["fed"]),
        ])
    if float(data.get("tax236H", 0)) > 0:
        rates = data.get("tax236HRates", [])
        if rates:
            rate_text = ", ".join(
                f"{r:g}%"
                for r in rates
            )
            label = f"236H Tax ({rate_text})"
        else:
            label = "236H Tax"
        summary_rows.append([
            label,
            fmt_money(data["tax236H"]),
        ])
    if not is_third_schedule_invoice and float(data.get("discount", 0)) > 0:
        summary_rows.append([
            "Less Discount 10%",
            f"{fmt_money(data['discount'])}",
        ])
    if float(data.get("st_wh", 0)) > 0:
        summary_rows.append([
            "Sales Tax WH",
            f"{fmt_money(data['st_wh'])}",
        ])
    # Grand total is always displayed.
    summary_rows.append([
        "Net Amount" if is_third_schedule_invoice else "Value Incl. of S.Tax",
        f"Rs. {fmt_money(data['grand_total'])}",
    ])
    summary_tbl = InvoiceTable(
        summary_rows,
        colWidths=[
            panel_width * 0.58,
            panel_width * 0.42,
        ],
        hAlign="RIGHT",
    )
    summary_style = [
        (
            "BACKGROUND",
            (0, 0),
            (-1, -1),
            summary_bg
        ),
        (
            "ALIGN",
            (0, 0),
            (0, -1),
            "LEFT"
        ),
        (
            "ALIGN",
            (1, 0),
            (1, -1),
            "RIGHT"
        ),
        (
            "TEXTCOLOR",
            (0, -1),
            (-1, -1),
            colors.white
        ),
        (
            "BACKGROUND",
            (0, -1),
            (-1, -1),
            brand_dark
        ),
        (
            "FONTNAME",
            (0, -1),
            (-1, -1),
            "Helvetica-Bold"
        ),
        (
            "LINEABOVE",
            (1, -1),
            (1, -1),
            1.2,
            brand
        ),
        (
            "LEFTPADDING",
            (0, 0),
            (-1, -1),
            9
        ),
        (
            "RIGHTPADDING",
            (0, 0),
            (-1, -1),
            10
        ),
        (
            "TOPPADDING",
            (0, 0),
            (-1, -1),
            6
        ),
        (
            "BOTTOMPADDING",
            (0, 0),
            (-1, -1),
            6
        ),
        (
            "VALIGN",
            (0, 0),
            (-1, -1),
            "MIDDLE"
        ),
        (
            "FONTSIZE",
            (0, 0),
            (-1, -2),
            8.6
        ),
        (
            "FONTSIZE",
            (0, -1),
            (-1, -1),
            10.5
        ),
    ]
    if is_third_schedule_invoice:
        summary_style.append(
            (
                "LINEABOVE",
                (1, 2),
                (1, 2),
                0.8,
                colors.HexColor("#aeb8c2"),
            )
        )
    summary_heading_style = ParagraphStyle(
        "SummaryHeading",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.2,
        leading=11.0,
        textColor=brand_dark,
        alignment=TA_RIGHT,
        spaceBefore=0,
        spaceAfter=0,
    )
    try:
        summary_tbl.setStyle(
            TableStyle(
                summary_style + [
                    (
                        "ROUNDEDCORNERS",
                        (0, 0),
                        (-1, -1),
                        6,
                    )
                ]
            )
        )
    except Exception:
        summary_tbl.setStyle(
            TableStyle(summary_style)
        )
    summary_wrap = InvoiceTable(
        [
            [
                "",
                Paragraph("INVOICE TOTALS", summary_heading_style),
            ],
            [
                "",
                summary_tbl,
            ]
        ],
        colWidths=[
            invoice_content_width - panel_width,
            panel_width,
        ],
    )
    summary_wrap.setStyle(
        TableStyle([
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "TOP"
            ),
            (
                "ALIGN",
                (0, 0),
                (0, 0),
                "LEFT"
            ),
            (
                "ALIGN",
                (1, 0),
                (1, 0),
                "RIGHT"
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                0
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                0
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                0
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                0
            ),
        ])
    )
    elements.append(
        KeepTogether(summary_wrap)
    )
    # =========================================================
    # BUILD PDF
    # =========================================================
    if data.get("is_draft"):
        def draw_page_watermark(canvas, _doc):
            draw_draft_watermark(
                canvas,
                A4[0] / 2,
                A4[1] / 2,
            )

        doc.build(
            elements,
            onFirstPage=draw_page_watermark,
            onLaterPages=draw_page_watermark,
        )
    else:
        doc.build(elements)
    buffer.seek(0)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf