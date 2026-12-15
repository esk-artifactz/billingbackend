from decimal import Decimal

from flask import Blueprint, abort

from app.db import db_cursor
from app.stock import adjust_stock, bill_totals_sql, insert_lines, line_items, lock_items
from app.utils import date_field, date_range_args, id_field, json_body, serialize, string_field

purchases_bp = Blueprint("purchases", __name__)

SELECT_PURCHASE = f"""
    SELECT p.id, p.supplier_id, s.name AS supplier_name, p.invoice_number, p.purchase_date,
           t.subtotal, t.gst_amount, t.subtotal + t.gst_amount AS total_amount, t.items,
           p.last_updated, p.last_updated_by, u.username AS last_updated_by_username
    FROM purchases p
    JOIN suppliers s ON s.id = p.supplier_id
    JOIN users u ON u.id = p.last_updated_by
    {bill_totals_sql("purchase_items", "purchase_id", "p")}
"""


def _validate():
    data = json_body()
    header = (
        id_field(data, "supplier_id"),
        string_field(data, "invoice_number", 50),
        date_field(data, "purchase_date"),
        id_field(data, "last_updated_by"),
    )
    return header, line_items(data)


def _apply_lines(cur, purchase_id, lines, user_id, old_lines=()):
    deltas = {}
    for item_id, quantity in old_lines:
        deltas[item_id] = deltas.get(item_id, Decimal(0)) - quantity
    for item_id, quantity, _, _ in lines:
        deltas[item_id] = deltas.get(item_id, Decimal(0)) + quantity
    items = lock_items(cur, deltas)
    lines = [(i, q, p, items[i]["gst"] if g is None else g) for i, q, p, g in lines]
    insert_lines(cur, "purchase_items", "purchase_id", purchase_id, lines)
    adjust_stock(cur, items, deltas, user_id, prices={i: p for i, _, p, _ in lines})


def _fetch(cur, purchase_id):
    cur.execute(f"{SELECT_PURCHASE} WHERE p.id = %s", (purchase_id,))
    return cur.fetchone()


@purchases_bp.get("")
def list_purchases():
    from_date, to_date = date_range_args()
    with db_cursor() as cur:
        cur.execute(
            f"{SELECT_PURCHASE} WHERE p.purchase_date BETWEEN %s AND %s ORDER BY p.purchase_date, p.id",
            (from_date, to_date),
        )
        return [serialize(r) for r in cur.fetchall()]


@purchases_bp.get("/<int:purchase_id>")
def get_purchase(purchase_id):
    with db_cursor() as cur:
        row = _fetch(cur, purchase_id)
    if not row:
        abort(404, "Purchase not found")
    return serialize(row)


@purchases_bp.post("")
def create_purchase():
    header, lines = _validate()
    with db_cursor() as cur:
        cur.execute(
            """INSERT INTO purchases (supplier_id, invoice_number, purchase_date, last_updated_by)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            header,
        )
        purchase_id = cur.fetchone()["id"]
        _apply_lines(cur, purchase_id, lines, header[3])
        row = _fetch(cur, purchase_id)
    return serialize(row), 201


@purchases_bp.put("/<int:purchase_id>")
def update_purchase(purchase_id):
    header, lines = _validate()
    with db_cursor() as cur:
        cur.execute(
            """UPDATE purchases
               SET supplier_id = %s, invoice_number = %s, purchase_date = %s, last_updated_by = %s,
                   last_updated = CURRENT_TIMESTAMP
               WHERE id = %s RETURNING id""",
            (*header, purchase_id),
        )
        if not cur.fetchone():
            abort(404, "Purchase not found")
        cur.execute("DELETE FROM purchase_items WHERE purchase_id = %s RETURNING item_id, quantity", (purchase_id,))
        old_lines = [(r["item_id"], r["quantity"]) for r in cur.fetchall()]
        _apply_lines(cur, purchase_id, lines, header[3], old_lines)
        row = _fetch(cur, purchase_id)
    return serialize(row)
