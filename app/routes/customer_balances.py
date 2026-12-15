from decimal import Decimal

from flask import Blueprint, abort, request

from app.db import db_cursor
from app.stock import PRICE_MAX
from app.utils import date_field, decimal_field, id_field, json_body, serialize

customer_balances_bp = Blueprint("customer_balances", __name__)


def _select(source="customer_balances"):
    return f"""
        SELECT b.id, b.customer_id, c.name AS customer_name, b.transaction_date,
               b.total_amount, b.paid_amount, b.balance_amount,
               b.last_updated, b.last_updated_by, u.username AS last_updated_by_username
        FROM {source} b
        JOIN customers c ON c.id = b.customer_id
        JOIN users u ON u.id = b.last_updated_by
    """


def _validate(is_update):
    data = json_body()
    default = None if is_update else Decimal(0)
    return (
        id_field(data, "customer_id"),
        date_field(data, "transaction_date"),
        decimal_field(data, "total_amount", PRICE_MAX, 2, default=default),
        decimal_field(data, "paid_amount", PRICE_MAX, 2, default=default),
        id_field(data, "last_updated_by"),
    )


@customer_balances_bp.get("")
def list_balances():
    customer_id = request.args.get("customer_id", type=int)
    where, params = ("WHERE b.customer_id = %s", (customer_id,)) if customer_id else ("", ())
    with db_cursor() as cur:
        cur.execute(f"{_select()} {where} ORDER BY b.transaction_date, b.id", params)
        return [serialize(r) for r in cur.fetchall()]


@customer_balances_bp.get("/<int:balance_id>")
def get_balance(balance_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE b.id = %s", (balance_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Customer balance not found")
    return serialize(row)


@customer_balances_bp.post("")
def create_balance():
    values = _validate(is_update=False)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO customer_balances
                        (customer_id, transaction_date, total_amount, paid_amount, last_updated_by)
                    VALUES (%s, %s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@customer_balances_bp.put("/<int:balance_id>")
def update_balance(balance_id):
    values = _validate(is_update=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE customer_balances
                    SET customer_id = %s, transaction_date = %s, total_amount = %s, paid_amount = %s,
                        last_updated_by = %s, last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, balance_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Customer balance not found")
    return serialize(row)
