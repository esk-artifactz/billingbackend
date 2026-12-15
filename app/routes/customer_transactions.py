from decimal import Decimal

from flask import Blueprint, abort, request

from app.db import BUSINESS_TIMEZONE, db_cursor
from app.stock import PRICE_MAX, STOCK_MAX
from app.utils import date_field, decimal_field, id_field, json_body, serialize

customer_transactions_bp = Blueprint("customer_transactions", __name__)


def _select(source="customer_transactions"):
    return f"""
        SELECT t.id, t.customer_id, c.name AS customer_name, t.transaction_date, t.full_box_count,
               t.empty_box_count, t.total_box_count, t.total_amount, t.paid_amount, t.balance_amount,
               t.last_updated, t.last_updated_by, u.username AS last_updated_by_username
        FROM {source} t
        JOIN customers c ON c.id = t.customer_id
        JOIN users u ON u.id = t.last_updated_by
    """


def _validate(is_update):
    data = json_body()
    default = None if is_update else Decimal(0)
    return (
        id_field(data, "customer_id"),
        date_field(data, "transaction_date"),
        decimal_field(data, "full_box_count", STOCK_MAX, 3, default=default),
        decimal_field(data, "empty_box_count", STOCK_MAX, 3, default=default),
        decimal_field(data, "total_amount", PRICE_MAX, 2, default=default),
        decimal_field(data, "paid_amount", PRICE_MAX, 2, default=default),
        id_field(data, "last_updated_by"),
    )


def add_sale(cur, sale_id, boxes, amount):
    cur.execute(
        """INSERT INTO customer_transactions
               (customer_id, transaction_date, full_box_count, total_amount, paid_amount, last_updated_by)
           SELECT customer_id, (sale_time AT TIME ZONE %(tz)s)::date, %(boxes)s, %(amount)s,
                  CASE WHEN payment_mode = 'Credit' THEN 0 ELSE %(amount)s END, created_by
           FROM sales WHERE id = %(sale_id)s AND customer_id IS NOT NULL
           ON CONFLICT (customer_id, transaction_date) DO UPDATE
           SET full_box_count = customer_transactions.full_box_count + EXCLUDED.full_box_count,
               total_amount = customer_transactions.total_amount + EXCLUDED.total_amount,
               paid_amount = customer_transactions.paid_amount + EXCLUDED.paid_amount,
               last_updated = CURRENT_TIMESTAMP, last_updated_by = EXCLUDED.last_updated_by""",
        {"tz": BUSINESS_TIMEZONE, "boxes": boxes, "amount": amount, "sale_id": sale_id},
    )


def reverse_sale(cur, sale_id, boxes, amount):
    cur.execute(
        """UPDATE customer_transactions t
           SET full_box_count = GREATEST(t.full_box_count - %(boxes)s, 0),
               total_amount = GREATEST(t.total_amount - %(amount)s, 0),
               paid_amount = GREATEST(t.paid_amount - CASE WHEN s.payment_mode = 'Credit' THEN 0 ELSE %(amount)s END, 0),
               last_updated = CURRENT_TIMESTAMP, last_updated_by = s.created_by
           FROM sales s
           WHERE s.id = %(sale_id)s AND t.customer_id = s.customer_id
             AND t.transaction_date = (s.sale_time AT TIME ZONE %(tz)s)::date""",
        {"tz": BUSINESS_TIMEZONE, "boxes": boxes, "amount": amount, "sale_id": sale_id},
    )


@customer_transactions_bp.get("")
def list_transactions():
    customer_id = request.args.get("customer_id", type=int)
    with db_cursor() as cur:
        if customer_id:
            cur.execute(f"{_select()} WHERE t.customer_id = %s ORDER BY t.transaction_date, t.id", (customer_id,))
        else:
            cur.execute(f"{_select()} ORDER BY t.transaction_date, t.id")
        return [serialize(r) for r in cur.fetchall()]


@customer_transactions_bp.get("/<int:transaction_id>")
def get_transaction(transaction_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE t.id = %s", (transaction_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Customer transaction not found")
    return serialize(row)


@customer_transactions_bp.post("")
def create_transaction():
    values = _validate(is_update=False)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO customer_transactions
                        (customer_id, transaction_date, full_box_count, empty_box_count, total_amount, paid_amount,
                         last_updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@customer_transactions_bp.put("/<int:transaction_id>")
def update_transaction(transaction_id):
    values = _validate(is_update=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE customer_transactions
                    SET customer_id = %s, transaction_date = %s, full_box_count = %s, empty_box_count = %s,
                        total_amount = %s, paid_amount = %s, last_updated_by = %s, last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, transaction_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Customer transaction not found")
    return serialize(row)
