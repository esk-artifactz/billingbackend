from decimal import Decimal

from flask import Blueprint, abort

from app.db import db_cursor
from app.routes.items import GST_MAX, PRICE_MAX, STOCK_MAX
from app.utils import date_field, decimal_field, id_field, json_body, serialize, string_field

purchases_bp = Blueprint("purchases", __name__)

SELECT_PURCHASE = """
    SELECT p.id, p.supplier_id, s.name AS supplier_name, p.invoice_number, p.purchase_date,
           t.subtotal, t.gst_amount, t.subtotal + t.gst_amount AS total_amount, t.items,
           p.last_updated, p.last_updated_by, u.username AS last_updated_by_username
    FROM purchases p
    JOIN suppliers s ON s.id = p.supplier_id
    JOIN users u ON u.id = p.last_updated_by
    CROSS JOIN LATERAL (
        SELECT ROUND(SUM(l.quantity * l.unit_price), 2) AS subtotal,
               ROUND(SUM(l.quantity * l.unit_price * l.gst / 100), 2) AS gst_amount,
               json_agg(json_build_object(
                   'item_id', l.item_id, 'item_name', i.item_name, 'unit', c.unit, 'quantity', l.quantity,
                   'unit_price', l.unit_price, 'gst', l.gst, 'amount', ROUND(l.quantity * l.unit_price, 2)
               ) ORDER BY l.id) AS items
        FROM purchase_items l
        JOIN items i ON i.id = l.item_id
        JOIN configuration c ON c.id = i.unit_id
        WHERE l.purchase_id = p.id
    ) t
"""


def _validate_lines(data):
    lines = data.get("items")
    if not isinstance(lines, list) or not lines or not all(isinstance(line, dict) for line in lines):
        abort(400, "'items' is required and must be a non-empty list of objects")
    parsed = []
    for line in lines:
        quantity = decimal_field(line, "quantity", STOCK_MAX, 3)
        if quantity == 0:
            abort(400, "'quantity' must be greater than 0")
        gst = decimal_field(line, "gst", GST_MAX, 2) if "gst" in line else None
        parsed.append((id_field(line, "item_id"), quantity, decimal_field(line, "unit_price", PRICE_MAX, 2), gst))
    if len({line[0] for line in parsed}) != len(parsed):
        abort(400, "Each item can appear only once per purchase")
    return parsed


def _validate():
    data = json_body()
    header = (
        id_field(data, "supplier_id"),
        string_field(data, "invoice_number", 50),
        date_field(data, "purchase_date"),
        id_field(data, "last_updated_by"),
    )
    return header, _validate_lines(data)


def _apply_lines(cur, purchase_id, lines, user_id, old_lines=()):
    deltas, prices = {}, {item_id: price for item_id, _, price, _ in lines}
    for item_id, quantity in old_lines:
        deltas[item_id] = deltas.get(item_id, Decimal(0)) - quantity
    for item_id, quantity, _, _ in lines:
        deltas[item_id] = deltas.get(item_id, Decimal(0)) + quantity
    ids = sorted(deltas)

    cur.execute("SELECT id, item_name, stock, gst FROM items WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (ids,))
    items = {row["id"]: row for row in cur.fetchall()}
    missing = sorted(set(prices) - set(items))
    if missing:
        abort(400, f"Items not found: {', '.join(map(str, missing))}")
    short = [items[i]["item_name"] for i in ids if items[i]["stock"] + deltas[i] < 0]
    if short:
        abort(409, f"Not enough stock to reverse purchase for: {', '.join(short)}")
    if any(items[i]["stock"] + deltas[i] > STOCK_MAX for i in ids):
        abort(400, f"Stock cannot exceed {STOCK_MAX}")

    cur.execute(
        """INSERT INTO purchase_items (purchase_id, item_id, quantity, unit_price, gst)
           SELECT %s, * FROM unnest(%s::bigint[], %s::numeric[], %s::numeric[], %s::numeric[])""",
        (
            purchase_id,
            [line[0] for line in lines],
            [line[1] for line in lines],
            [line[2] for line in lines],
            [line[3] if line[3] is not None else items[line[0]]["gst"] for line in lines],
        ),
    )
    cur.execute(
        """UPDATE items i
           SET stock = i.stock + d.delta, purchase_price = COALESCE(d.price, i.purchase_price),
               last_updated = CURRENT_TIMESTAMP, last_updated_by = %s
           FROM unnest(%s::bigint[], %s::numeric[], %s::numeric[]) AS d(id, delta, price)
           WHERE i.id = d.id""",
        (user_id, ids, [deltas[i] for i in ids], [prices.get(i) for i in ids]),
    )


def _fetch(cur, purchase_id):
    cur.execute(f"{SELECT_PURCHASE} WHERE p.id = %s", (purchase_id,))
    return cur.fetchone()


@purchases_bp.get("")
def list_purchases():
    with db_cursor() as cur:
        cur.execute(f"{SELECT_PURCHASE} ORDER BY p.id")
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
