from decimal import Decimal

from flask import Blueprint, abort, request

from app.db import BUSINESS_TIMEZONE, db_cursor
from app.stock import STOCK_MAX
from app.utils import date_field, decimal_field, id_field, json_body, serialize

customer_transactions_bp = Blueprint("customer_transactions", __name__)

SALE_DATE = "(s.sale_time AT TIME ZONE %(tz)s)::date"


def _select(source="customer_transactions"):
    return f"""
        SELECT t.id, t.customer_id, c.name AS customer_name, t.item_id, i.item_name, t.transaction_date,
               t.full_box_count, t.empty_box_count, t.total_box_count,
               t.last_updated, t.last_updated_by, u.username AS last_updated_by_username
        FROM {source} t
        JOIN customers c ON c.id = t.customer_id
        JOIN items i ON i.id = t.item_id
        JOIN users u ON u.id = t.last_updated_by
    """


def _validate(is_update):
    data = json_body()
    default = None if is_update else Decimal(0)
    return (
        id_field(data, "customer_id"),
        id_field(data, "item_id"),
        date_field(data, "transaction_date"),
        decimal_field(data, "full_box_count", STOCK_MAX, 3, default=default),
        decimal_field(data, "empty_box_count", STOCK_MAX, 3, default=default),
        id_field(data, "last_updated_by"),
    )


def add_sale(cur, sale_id, amount):
    params = {"tz": BUSINESS_TIMEZONE, "sale_id": sale_id, "amount": amount}
    cur.execute(
        f"""INSERT INTO customer_transactions
                (customer_id, item_id, transaction_date, full_box_count, last_updated_by)
            SELECT s.customer_id, l.item_id, {SALE_DATE}, l.quantity, s.created_by
            FROM sales s JOIN sale_items l ON l.sale_id = s.id
            WHERE s.id = %(sale_id)s AND s.customer_id IS NOT NULL
            ON CONFLICT (customer_id, item_id, transaction_date) DO UPDATE
            SET full_box_count = customer_transactions.full_box_count + EXCLUDED.full_box_count,
                last_updated = CURRENT_TIMESTAMP, last_updated_by = EXCLUDED.last_updated_by""",
        params,
    )
    cur.execute(
        f"""INSERT INTO customer_balances (customer_id, transaction_date, total_amount, paid_amount, last_updated_by)
            SELECT s.customer_id, {SALE_DATE}, %(amount)s,
                   CASE WHEN s.payment_mode = 'Credit' THEN 0 ELSE %(amount)s END, s.created_by
            FROM sales s WHERE s.id = %(sale_id)s AND s.customer_id IS NOT NULL
            ON CONFLICT (customer_id, transaction_date) DO UPDATE
            SET total_amount = customer_balances.total_amount + EXCLUDED.total_amount,
                paid_amount = customer_balances.paid_amount + EXCLUDED.paid_amount,
                last_updated = CURRENT_TIMESTAMP, last_updated_by = EXCLUDED.last_updated_by""",
        params,
    )
    cur.execute(
        f"""INSERT INTO customer_payments (customer_id, payment_date, amount, payment_mode, sale_id, created_by)
            SELECT s.customer_id, {SALE_DATE}, %(amount)s, s.payment_mode, s.id, s.created_by
            FROM sales s
            WHERE s.id = %(sale_id)s AND s.customer_id IS NOT NULL AND s.payment_mode <> 'Credit'
              AND %(amount)s > 0""",
        params,
    )


def reverse_sale(cur, sale_id, amount):
    params = {"tz": BUSINESS_TIMEZONE, "sale_id": sale_id, "amount": amount}
    cur.execute(
        f"""UPDATE customer_transactions t
            SET full_box_count = GREATEST(t.full_box_count - l.quantity, 0),
                last_updated = CURRENT_TIMESTAMP, last_updated_by = s.created_by
            FROM sales s JOIN sale_items l ON l.sale_id = s.id
            WHERE s.id = %(sale_id)s AND t.customer_id = s.customer_id AND t.item_id = l.item_id
              AND t.transaction_date = {SALE_DATE}""",
        params,
    )
    cur.execute(
        f"""UPDATE customer_balances b
            SET total_amount = GREATEST(b.total_amount - %(amount)s, 0),
                paid_amount = GREATEST(b.paid_amount - CASE WHEN s.payment_mode = 'Credit' THEN 0 ELSE %(amount)s END, 0),
                last_updated = CURRENT_TIMESTAMP, last_updated_by = s.created_by
            FROM sales s
            WHERE s.id = %(sale_id)s AND b.customer_id = s.customer_id AND b.transaction_date = {SALE_DATE}""",
        params,
    )


def apply_sale_return(cur, sale_id, return_id, amount, refund_mode, user_id):
    params = {"tz": BUSINESS_TIMEZONE, "sale_id": sale_id, "return_id": return_id, "amount": amount,
              "refund_mode": refund_mode, "user_id": user_id}
    cur.execute(
        f"""UPDATE customer_transactions t
            SET full_box_count = GREATEST(t.full_box_count - l.quantity, 0),
                last_updated = CURRENT_TIMESTAMP, last_updated_by = %(user_id)s
            FROM sales s JOIN sales_return_items l ON l.return_id = %(return_id)s
            WHERE s.id = %(sale_id)s AND t.customer_id = s.customer_id AND t.item_id = l.item_id
              AND t.transaction_date = {SALE_DATE}""",
        params,
    )
    cur.execute(
        f"""UPDATE customer_balances b
            SET total_amount = GREATEST(b.total_amount - %(amount)s, 0),
                paid_amount = GREATEST(b.paid_amount - CASE WHEN %(refund_mode)s = 'Adjust' THEN 0 ELSE %(amount)s END, 0),
                last_updated = CURRENT_TIMESTAMP, last_updated_by = %(user_id)s
            FROM sales s
            WHERE s.id = %(sale_id)s AND b.customer_id = s.customer_id AND b.transaction_date = {SALE_DATE}""",
        params,
    )
    cur.execute(
        """INSERT INTO customer_payments
               (customer_id, payment_date, amount, payment_mode, sales_return_id, notes, created_by)
           SELECT s.customer_id, (CURRENT_TIMESTAMP AT TIME ZONE %(tz)s)::date, 0 - %(amount)s, %(refund_mode)s,
                  %(return_id)s, 'Refund for ' || s.invoice_number, %(user_id)s
           FROM sales s
           WHERE s.id = %(sale_id)s AND s.customer_id IS NOT NULL AND %(refund_mode)s <> 'Adjust' AND %(amount)s > 0""",
        params,
    )


@customer_transactions_bp.get("")
def list_transactions():
    filters, params = [], []
    for field in ("customer_id", "item_id"):
        value = request.args.get(field, type=int)
        if value:
            filters.append(f"t.{field} = %s")
            params.append(value)
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    with db_cursor() as cur:
        cur.execute(f"{_select()} {where} ORDER BY t.transaction_date, t.id", params)
        return [serialize(r) for r in cur.fetchall()]


@customer_transactions_bp.post("/empty-return")
def return_empties():
    data = json_body()
    params = {
        "customer_id": id_field(data, "customer_id"),
        "item_id": id_field(data, "item_id"),
        "count": decimal_field(data, "empty_box_count", STOCK_MAX, 3),
        "date": date_field(data, "transaction_date", required=False),
        "user_id": id_field(data, "last_updated_by"),
        "tz": BUSINESS_TIMEZONE,
    }
    if params["count"] == 0:
        abort(400, "'empty_box_count' must be greater than 0")
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ups AS (
                    INSERT INTO customer_transactions
                        (customer_id, item_id, transaction_date, empty_box_count, last_updated_by)
                    VALUES (%(customer_id)s, %(item_id)s,
                            COALESCE(%(date)s, (CURRENT_TIMESTAMP AT TIME ZONE %(tz)s)::date),
                            %(count)s, %(user_id)s)
                    ON CONFLICT (customer_id, item_id, transaction_date) DO UPDATE
                    SET empty_box_count = customer_transactions.empty_box_count + EXCLUDED.empty_box_count,
                        last_updated = CURRENT_TIMESTAMP, last_updated_by = EXCLUDED.last_updated_by
                    RETURNING *
                ) {_select("ups")}""",
            params,
        )
        row = cur.fetchone()
    return serialize(row)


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
                        (customer_id, item_id, transaction_date, full_box_count, empty_box_count, last_updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING *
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
                    SET customer_id = %s, item_id = %s, transaction_date = %s, full_box_count = %s,
                        empty_box_count = %s, last_updated_by = %s, last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, transaction_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Customer transaction not found")
    return serialize(row)
