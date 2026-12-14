from decimal import Decimal

from flask import Blueprint, abort

from app.db import db_cursor
from app.utils import bool_field, decimal_field, id_field, json_body, serialize, string_field

items_bp = Blueprint("items", __name__)

PRICE_MAX = Decimal("9999999999.99")
STOCK_MAX = Decimal("999999999.999")
GST_MAX = Decimal(100)


def _select(source="items"):
    return f"""
        SELECT i.id, i.item_name, i.unit_id, c.unit, i.purchase_price, i.selling_price, i.mrp, i.gst,
               i.stock, i.active, i.last_updated, i.last_updated_by, u.username AS last_updated_by_username
        FROM {source} i
        JOIN configuration c ON c.id = i.unit_id
        JOIN users u ON u.id = i.last_updated_by
    """


def _validate(is_update):
    data = json_body()
    values = (
        string_field(data, "item_name", 150),
        id_field(data, "unit_id"),
        decimal_field(data, "purchase_price", PRICE_MAX, 2),
        decimal_field(data, "selling_price", PRICE_MAX, 2),
        decimal_field(data, "mrp", PRICE_MAX, 2),
        decimal_field(data, "gst", GST_MAX, 2),
        decimal_field(data, "stock", STOCK_MAX, 3, default=None if is_update else Decimal(0)),
        bool_field(data, "active", default=None if is_update else True),
        id_field(data, "last_updated_by"),
    )
    if values[3] > values[4]:
        abort(400, "'selling_price' cannot be greater than 'mrp'")
    return values


@items_bp.get("")
def list_items():
    with db_cursor() as cur:
        cur.execute(f"{_select()} ORDER BY i.id")
        return [serialize(r) for r in cur.fetchall()]


@items_bp.get("/<int:item_id>")
def get_item(item_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE i.id = %s", (item_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Item not found")
    return serialize(row)


@items_bp.post("")
def create_item():
    values = _validate(is_update=False)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO items (item_name, unit_id, purchase_price, selling_price, mrp, gst, stock,
                                       active, last_updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@items_bp.put("/<int:item_id>")
def update_item(item_id):
    values = _validate(is_update=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE items
                    SET item_name = %s, unit_id = %s, purchase_price = %s, selling_price = %s, mrp = %s,
                        gst = %s, stock = %s, active = %s, last_updated_by = %s,
                        last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, item_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Item not found")
    return serialize(row)
