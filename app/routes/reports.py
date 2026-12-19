from decimal import Decimal

from flask import Blueprint

from app.db import BUSINESS_TIMEZONE, PAYMENT_MODES, db_cursor
from app.routes.purchases import SELECT_PURCHASE
from app.routes.sales import SALE_IN_RANGE
from app.utils import date_range_args, serialize

reports_bp = Blueprint("reports", __name__)

PURCHASE_IN_RANGE = "p.purchase_date BETWEEN %(from)s AND %(to)s"

LINE_TOTALS = """
    SUM(l.quantity) AS quantity,
    ROUND(SUM(l.quantity * l.unit_price), 2) AS amount,
    ROUND(SUM(l.quantity * l.unit_price * (1 + l.gst / 100)), 2) AS total_amount
"""

SALES_BY_MODE = f"""
    SELECT b.payment_mode, COUNT(*) AS count, SUM(b.subtotal) AS subtotal, SUM(b.gst_amount) AS gst_amount
    FROM (
        SELECT s.id, s.payment_mode,
               ROUND(SUM(l.quantity * l.unit_price), 2) AS subtotal,
               ROUND(SUM(l.quantity * l.unit_price * l.gst / 100), 2) AS gst_amount
        FROM sales s JOIN sale_items l ON l.sale_id = s.id
        WHERE {SALE_IN_RANGE}
        GROUP BY s.id, s.payment_mode
    ) b
    GROUP BY b.payment_mode
"""

ITEMS = f"""
    WITH sold AS (
        SELECT l.item_id, {LINE_TOTALS}
        FROM sales s JOIN sale_items l ON l.sale_id = s.id
        WHERE {SALE_IN_RANGE}
        GROUP BY l.item_id
    ), bought AS (
        SELECT l.item_id, {LINE_TOTALS}
        FROM purchases p JOIN purchase_items l ON l.purchase_id = p.id
        WHERE {PURCHASE_IN_RANGE}
        GROUP BY l.item_id
    )
    SELECT i.id AS item_id, i.item_name,
           COALESCE(b.quantity, 0) AS purchased_quantity, COALESCE(b.amount, 0) AS purchased_amount,
           COALESCE(b.total_amount, 0) AS purchased_total_amount,
           COALESCE(s.quantity, 0) AS sold_quantity, COALESCE(s.amount, 0) AS sold_amount,
           COALESCE(s.total_amount, 0) AS sold_total_amount,
           i.stock AS current_stock
    FROM items i
    LEFT JOIN sold s ON s.item_id = i.id
    LEFT JOIN bought b ON b.item_id = i.id
    WHERE s.item_id IS NOT NULL OR b.item_id IS NOT NULL
    ORDER BY i.item_name
"""


def _totals(rows):
    subtotal = sum((r["subtotal"] for r in rows), Decimal(0))
    gst_amount = sum((r["gst_amount"] for r in rows), Decimal(0))
    return {"subtotal": subtotal, "gst_amount": gst_amount, "total_amount": subtotal + gst_amount}


@reports_bp.get("/sales")
def sales_report():
    from_date, to_date = date_range_args()
    params = {"from": from_date, "to": to_date, "tz": BUSINESS_TIMEZONE}
    with db_cursor() as cur:
        cur.execute(SALES_BY_MODE, params)
        modes = {r["payment_mode"]: r for r in cur.fetchall()}
        cur.execute(f"{SELECT_PURCHASE} WHERE {PURCHASE_IN_RANGE} ORDER BY p.purchase_date, p.id", params)
        invoices = cur.fetchall()
        cur.execute(ITEMS, params)
        items = [serialize(r) for r in cur.fetchall()]

    sales = _totals(modes.values())
    purchases = _totals(invoices)
    return {
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "summary": serialize({
            "sales_total": sales["total_amount"],
            "purchase_total": purchases["total_amount"],
            "difference": sales["total_amount"] - purchases["total_amount"],
        }),
        "sales": {
            "count": sum(r["count"] for r in modes.values()),
            **serialize(sales),
            "by_payment_mode": {
                mode: {"count": row["count"], "total_amount": float(row["subtotal"] + row["gst_amount"])}
                if (row := modes.get(mode)) else {"count": 0, "total_amount": 0.0}
                for mode in PAYMENT_MODES
            },
        },
        "purchases": {"count": len(invoices), **serialize(purchases), "invoices": [serialize(r) for r in invoices]},
        "items": items,
    }
