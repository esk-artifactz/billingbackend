from decimal import Decimal

from flask import Blueprint, abort

from app.db import BUSINESS_TIMEZONE, PAYMENT_MODES, db_cursor
from app.routes.customer_transactions import add_sale, reverse_sale
from app.stock import adjust_stock, bill_totals_sql, insert_lines, line_items, lock_items
from app.utils import date_range_args, id_field, json_body, serialize

sales_bp = Blueprint("sales", __name__)

SALE_IN_RANGE = """s.sale_time >= %(from)s::timestamp AT TIME ZONE %(tz)s
    AND s.sale_time < (%(to)s + 1)::timestamp AT TIME ZONE %(tz)s"""

SELECT_SALE = f"""
    SELECT s.id, s.invoice_number, s.customer_id, c.name AS customer_name, s.payment_mode, s.sale_time,
           t.subtotal, t.gst_amount, s.round_off, t.subtotal + t.gst_amount + s.round_off AS total_amount, t.items,
           s.created_by, u.username AS created_by_username
    FROM sales s
    LEFT JOIN customers c ON c.id = s.customer_id
    JOIN users u ON u.id = s.created_by
    {bill_totals_sql("sale_items", "sale_id", "s")}
"""


def _validate():
    data = json_body()
    customer_id = id_field(data, "customer_id") if data.get("customer_id") is not None else None
    payment_mode = data.get("payment_mode", "Cash")
    if payment_mode not in PAYMENT_MODES:
        abort(400, f"'payment_mode' must be one of: {', '.join(PAYMENT_MODES)}")
    if payment_mode == "Credit" and customer_id is None:
        abort(400, "'customer_id' is required for Credit sales")
    header = (customer_id, payment_mode, _round_off(data), id_field(data, "created_by"))
    return header, line_items(data, price_required=False)


def _round_off(data):
    value = data.get("round_off", 0)
    if value is None:
        return Decimal(0)
    number = Decimal(str(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if number is None or not number.is_finite() or abs(number) >= 1 or number.as_tuple().exponent < -2:
        abort(400, "'round_off' must be a number between -0.99 and 0.99 with at most 2 decimals")
    return number


def _next_invoice_number(cur):
    cur.execute(
        """INSERT INTO sale_invoice_sequences (invoice_date, last_serial)
           VALUES ((CURRENT_TIMESTAMP AT TIME ZONE %s)::date, 1)
           ON CONFLICT (invoice_date) DO UPDATE SET last_serial = sale_invoice_sequences.last_serial + 1
           RETURNING invoice_date, last_serial""",
        (BUSINESS_TIMEZONE,),
    )
    row = cur.fetchone()
    return f"INV/{row['invoice_date']:%Y%m%d}/{row['last_serial']:04d}"


def _fetch(cur, sale_id):
    cur.execute(f"{SELECT_SALE} WHERE s.id = %s", (sale_id,))
    return cur.fetchone()


@sales_bp.get("")
def list_sales():
    from_date, to_date = date_range_args()
    params = {"from": from_date, "to": to_date, "tz": BUSINESS_TIMEZONE}
    with db_cursor() as cur:
        cur.execute(f"{SELECT_SALE} WHERE {SALE_IN_RANGE} ORDER BY s.sale_time, s.id", params)
        sales = [serialize(r) for r in cur.fetchall()]
        cur.execute(
            f"""SELECT COALESCE(ROUND(SUM(l.quantity * l.unit_price * (1 + l.gst / 100)), 2), 0)
                       + (SELECT COALESCE(SUM(s.round_off), 0) FROM sales s WHERE {SALE_IN_RANGE}) AS total_amount
                FROM sales s JOIN sale_items l ON l.sale_id = s.id
                WHERE {SALE_IN_RANGE}""",
            params,
        )
        total = cur.fetchone()
    return {
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "count": len(sales),
        **serialize(total),
        "sales": sales,
    }


@sales_bp.get("/<int:sale_id>")
def get_sale(sale_id):
    with db_cursor() as cur:
        row = _fetch(cur, sale_id)
    if not row:
        abort(404, "Sale not found")
    return serialize(row)


@sales_bp.post("")
def create_sale():
    header, lines = _validate()
    with db_cursor() as cur:
        cur.execute(
            """INSERT INTO sales (invoice_number, customer_id, payment_mode, round_off, created_by)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (_next_invoice_number(cur), *header),
        )
        sale_id = cur.fetchone()["id"]
        items = lock_items(cur, [line[0] for line in lines])
        lines = [
            (i, q, items[i]["selling_price"] if p is None else p, items[i]["gst"] if g is None else g)
            for i, q, p, g in lines
        ]
        above_mrp = [items[i]["item_name"] for i, _, p, _ in lines if p > items[i]["mrp"]]
        if above_mrp:
            abort(400, f"'unit_price' cannot exceed MRP for: {', '.join(above_mrp)}")
        insert_lines(cur, "sale_items", "sale_id", sale_id, lines)
        adjust_stock(cur, items, {i: -q for i, q, _, _ in lines}, header[3])
        row = _fetch(cur, sale_id)
        add_sale(cur, sale_id, row["total_amount"])
    return serialize(row), 201


@sales_bp.delete("/<int:sale_id>")
def delete_sale(sale_id):
    with db_cursor() as cur:
        cur.execute("SELECT created_by FROM sales WHERE id = %s FOR UPDATE", (sale_id,))
        sale = cur.fetchone()
        if not sale:
            abort(404, "Sale not found")
        cur.execute("SELECT 1 FROM sales_returns WHERE sale_id = %s LIMIT 1", (sale_id,))
        if cur.fetchone():
            abort(409, "Sale has returns and cannot be deleted")
        cur.execute("SELECT item_id, quantity FROM sale_items WHERE sale_id = %s", (sale_id,))
        deltas = {r["item_id"]: r["quantity"] for r in cur.fetchall()}
        if deltas:
            adjust_stock(cur, lock_items(cur, deltas), deltas, sale["created_by"])
            reverse_sale(cur, sale_id, _fetch(cur, sale_id)["total_amount"])
        cur.execute("DELETE FROM sales WHERE id = %s", (sale_id,))
    return "", 204
