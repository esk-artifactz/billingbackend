import re
from decimal import Decimal

from flask import Blueprint, abort
from psycopg2.errors import ForeignKeyViolation

from app.db import CUSTOMER_PAYMENT_MODES, db_cursor
from app.stock import PRICE_MAX
from app.utils import (bool_field, decimal_field, gstin_field, id_field, json_body, optional_string_field, serialize,
                       string_field)

customers_bp = Blueprint("customers", __name__)

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _select(source="customers"):
    return f"""
        SELECT c.id, c.name, c.phone, c.email, c.gstin, c.address, c.has_deposit, c.deposit_amount,
               c.last_updated, c.last_updated_by, u.username AS last_updated_by_username
        FROM {source} c JOIN users u ON u.id = c.last_updated_by
    """


def _deposit(data, is_update):
    has_deposit = bool_field(data, "has_deposit", default=None if is_update else False)
    if not has_deposit:
        if data.get("deposit_amount") not in (None, 0):
            abort(400, "'deposit_amount' must be 0 or omitted when 'has_deposit' is false")
        return False, Decimal(0)
    amount = decimal_field(data, "deposit_amount", PRICE_MAX, 2)
    if amount == 0:
        abort(400, "'deposit_amount' must be greater than 0 when 'has_deposit' is true")
    return True, amount


def _validate(is_update=False):
    data = json_body()
    email = optional_string_field(data, "email", 150)
    if email and not EMAIL_PATTERN.match(email):
        abort(400, "'email' must be a valid email address")
    return (
        string_field(data, "name", 150),
        optional_string_field(data, "phone", 20),
        email,
        gstin_field(data),
        optional_string_field(data, "address", 300),
        *_deposit(data, is_update),
        id_field(data, "last_updated_by"),
    )


@customers_bp.get("")
def list_customers():
    with db_cursor() as cur:
        cur.execute(f"{_select()} ORDER BY c.id")
        return [serialize(r) for r in cur.fetchall()]


@customers_bp.get("/<int:customer_id>")
def get_customer(customer_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE c.id = %s", (customer_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Customer not found")
    return serialize(row)


@customers_bp.get("/<int:customer_id>/summary")
def get_customer_summary(customer_id):
    with db_cursor() as cur:
        cur.execute(
            """SELECT id AS customer_id, name AS customer_name, has_deposit, deposit_amount
               FROM customers WHERE id = %s""",
            (customer_id,),
        )
        customer = cur.fetchone()
        if not customer:
            abort(404, "Customer not found")
        cur.execute(
            """SELECT COALESCE(SUM(total_amount), 0) AS total_amount, COALESCE(SUM(paid_amount), 0) AS paid_amount,
                      COALESCE(SUM(balance_amount), 0) AS pending_amount
               FROM customer_balances WHERE customer_id = %s""",
            (customer_id,),
        )
        amounts = cur.fetchone()
        cur.execute(
            """SELECT t.item_id, i.item_name, SUM(t.full_box_count) AS full_box_count,
                      SUM(t.empty_box_count) AS empty_box_count, SUM(t.total_box_count) AS total_box_count,
                      SUM(t.full_box_count) - SUM(t.empty_box_count) AS pending_empty_count
               FROM customer_transactions t JOIN items i ON i.id = t.item_id
               WHERE t.customer_id = %s
               GROUP BY t.item_id, i.item_name ORDER BY i.item_name""",
            (customer_id,),
        )
        items = [serialize(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT payment_mode, SUM(amount) AS amount FROM customer_payments WHERE customer_id = %s GROUP BY payment_mode",
            (customer_id,),
        )
        paid_by_mode = {r["payment_mode"]: float(r["amount"]) for r in cur.fetchall()}
    counts = ("full_box_count", "empty_box_count", "total_box_count", "pending_empty_count")
    return {
        **serialize(customer),
        **serialize(amounts),
        "cylinders": {k: sum(item[k] for item in items) for k in counts},
        "items": items,
        "payments_by_mode": {mode: paid_by_mode.get(mode, 0.0) for mode in CUSTOMER_PAYMENT_MODES},
    }


@customers_bp.post("")
def create_customer():
    values = _validate()
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO customers (name, phone, email, gstin, address, has_deposit, deposit_amount, last_updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@customers_bp.put("/<int:customer_id>")
def update_customer(customer_id):
    values = _validate(is_update=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE customers
                    SET name = %s, phone = %s, email = %s, gstin = %s, address = %s,
                        has_deposit = %s, deposit_amount = %s, last_updated_by = %s,
                        last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, customer_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Customer not found")
    return serialize(row)


@customers_bp.delete("/<int:customer_id>")
def delete_customer(customer_id):
    try:
        with db_cursor() as cur:
            cur.execute("DELETE FROM customers WHERE id = %s RETURNING id", (customer_id,))
            deleted = cur.fetchone()
    except ForeignKeyViolation:
        abort(409, "Customer has sales, transactions or payments and cannot be deleted")
    if not deleted:
        abort(404, "Customer not found")
    return "", 204
