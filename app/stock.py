from decimal import Decimal

from flask import abort

from app.utils import decimal_field, id_field

PRICE_MAX = Decimal("9999999999.99")
STOCK_MAX = Decimal("999999999.999")
GST_MAX = Decimal(100)


def line_items(data, price_required=True):
    lines = data.get("items")
    if not isinstance(lines, list) or not lines or not all(isinstance(line, dict) for line in lines):
        abort(400, "'items' is required and must be a non-empty list of objects")
    parsed = []
    for line in lines:
        quantity = decimal_field(line, "quantity", STOCK_MAX, 3)
        if quantity == 0:
            abort(400, "'quantity' must be greater than 0")
        price = decimal_field(line, "unit_price", PRICE_MAX, 2) if price_required or "unit_price" in line else None
        gst = decimal_field(line, "gst", GST_MAX, 2) if "gst" in line else None
        parsed.append((id_field(line, "item_id"), quantity, price, gst))
    if len({line[0] for line in parsed}) != len(parsed):
        abort(400, "Each item can appear only once per bill")
    return parsed


def lock_items(cur, ids):
    cur.execute(
        "SELECT id, item_name, stock, gst, selling_price, mrp FROM items WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
        (sorted(ids),),
    )
    items = {row["id"]: row for row in cur.fetchall()}
    missing = sorted(set(ids) - set(items))
    if missing:
        abort(400, f"Items not found: {', '.join(map(str, missing))}")
    return items


def insert_lines(cur, table, parent_column, parent_id, lines):
    cur.execute(
        f"""INSERT INTO {table} ({parent_column}, item_id, quantity, unit_price, gst)
            SELECT %s, * FROM unnest(%s::bigint[], %s::numeric[], %s::numeric[], %s::numeric[])""",
        (parent_id, *(list(column) for column in zip(*lines))),
    )


def adjust_stock(cur, items, deltas, user_id, prices=None):
    ids, prices = sorted(deltas), prices or {}
    short = [items[i]["item_name"] for i in ids if items[i]["stock"] + deltas[i] < 0]
    if short:
        abort(409, f"Not enough stock for: {', '.join(short)}")
    if any(items[i]["stock"] + deltas[i] > STOCK_MAX for i in ids):
        abort(400, f"Stock cannot exceed {STOCK_MAX}")
    cur.execute(
        """UPDATE items i
           SET stock = i.stock + d.delta, purchase_price = COALESCE(d.price, i.purchase_price),
               last_updated = CURRENT_TIMESTAMP, last_updated_by = %s
           FROM unnest(%s::bigint[], %s::numeric[], %s::numeric[]) AS d(id, delta, price)
           WHERE i.id = d.id""",
        (user_id, ids, [deltas[i] for i in ids], [prices.get(i) for i in ids]),
    )


def bill_totals_sql(lines_table, parent_column, parent_alias):
    return f"""
        CROSS JOIN LATERAL (
            SELECT ROUND(SUM(l.quantity * l.unit_price), 2) AS subtotal,
                   ROUND(SUM(l.quantity * l.unit_price * l.gst / 100), 2) AS gst_amount,
                   json_agg(json_build_object(
                       'item_id', l.item_id, 'item_name', i.item_name, 'unit', c.unit, 'quantity', l.quantity,
                       'unit_price', l.unit_price, 'gst', l.gst, 'amount', ROUND(l.quantity * l.unit_price, 2)
                   ) ORDER BY l.id) AS items
            FROM {lines_table} l
            JOIN items i ON i.id = l.item_id
            JOIN configuration c ON c.id = i.unit_id
            WHERE l.{parent_column} = {parent_alias}.id
        ) t
    """
