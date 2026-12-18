from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import pandas as pd

def build_invoice_payloads_from_excel(df):
    invoices = []
    df = df.fillna({
        "fixedNotifiedValueOrRetailPrice": 0,
        "salesTaxWithheldAtSource": 0,
        "discount": 0,
        "furtherTax": 0,
        "fedPayable": 0,
        "itemRate": 0,
        "tax236HRate": 0,
        "tax236H": 0,
    })
    grouped = df.groupby("excelInvoiceId", sort=False)
    for excel_id, rows in grouped:
        rows = rows.sort_index()
        if rows["buyerNTNCNIC"].nunique() > 1:
            raise ValueError(
                f"Inconsistent buyerNTNCNIC in invoice {excel_id}"
            )
        first = rows.iloc[0]
        items = []
        for r in rows.itertuples(index=False):
            rate_val = r.rate
            if isinstance(rate_val, (int, float)):
                rate_val = f"{int(rate_val * 100)}%"
            else:
                rate_val = str(rate_val)
            items.append({
                "hsCode": safe_str(r.hsCode).split("-")[0].strip().replace("\xa0", ""),
                "productDescription": safe_str(r.productDescription),
                "rate": format_rate(r.rate),
                "itemRate": safe_float(r.itemRate),
                "uoM": safe_str(r.uoM),
                "quantity": safe_float(r.quantity),
                "valueSalesExcludingST": safe_float(r.valueSalesExcludingST),
                "salesTaxApplicable": safe_float(r.salesTaxApplicable),
                "totalValues": safe_float(r.totalValues),
                "fixedNotifiedValueOrRetailPrice": safe_float(r.fixedNotifiedValueOrRetailPrice),
                "salesTaxWithheldAtSource": safe_float(r.salesTaxWithheldAtSource),
                "furtherTax": safe_float(r.furtherTax),
                "extraTax": safe_float(r.extraTax),
                "fedPayable": safe_float(r.fedPayable),
                "discount": safe_float(r.discount),
                "tax236HRate": safe_float(r.tax236HRate),
                "tax236H": safe_float(r.tax236H),
                "saleType": safe_str(r.saleType),
                "sroScheduleNo": safe_str(r.sroScheduleNo),
                "sroItemSerialNo": safe_str(r.sroItemSerialNo),
            })
        payload = {
            "excelInvoiceId": safe_str(excel_id),
            "internalInvoiceNo": safe_str(first.internalInvoiceNo),
            "invoiceType": safe_str(first.invoiceType),
            "invoiceDate": safe_str(first.invoiceDate).split(" ")[0],
            "invoiceRefNo": safe_str(first.invoiceRefNo),
            "sellerNTNCNIC": safe_str(first.sellerNTNCNIC),
            "sellerSTRN": safe_str(first.sellerSTRN),
            "sellerBusinessName": safe_str(first.sellerBusinessName),
            "sellerProvince": safe_str(first.sellerProvince),
            "sellerAddress": safe_str(first.sellerAddress),
            "buyerNTNCNIC": safe_str(first.buyerNTNCNIC),
            "buyerSTRN": safe_str(first.buyerSTRN),
            "buyerBusinessName": safe_str(first.buyerBusinessName),
            "buyerProvince": safe_str(first.buyerProvince),
            "buyerAddress": safe_str(first.buyerAddress),
            "buyerRegistrationType": safe_str(first.buyerRegistrationType),
            "items": items
        }
        invoices.append(payload)
    return invoices


def calculate_invoice_totals(invoices):
    fields = (
        "quantity",
        "valueSalesExcludingST",
        "salesTaxApplicable",
        "totalValues",
    )
    totals = {field: Decimal("0") for field in fields}
    for invoice in invoices:
        for item in invoice.get("items", []):
            for field in fields:
                totals[field] += Decimal(str(item.get(field) or 0))
    return {
        field: float(value.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        ))
        for field, value in totals.items()
    }


def format_rate(val):
    if val is None or pd.isna(val):
        return ""
    if isinstance(val, (int, float)):
        percent = val * 100
        return f"{percent:.2f}".rstrip("0").rstrip(".") + "%"
    rate = str(val).strip()
    has_percent = rate.endswith("%")
    numeric_rate = rate[:-1].strip() if has_percent else rate
    try:
        rounded_rate = Decimal(numeric_rate).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
    except InvalidOperation:
        return rate
    formatted_rate = format(rounded_rate, ".2f").rstrip("0").rstrip(".")
    return formatted_rate + ("%" if has_percent else "")

def safe_float(val, default=0.0):
    if val is None or pd.isna(val):
        return default
    return float(
        Decimal(str(val)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
    )

def safe_str(val):
    if val is None or pd.isna(val):
        return ""
    return str(val).strip()