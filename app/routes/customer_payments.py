from flask import Blueprint, abort, request

from app.db import BUSINESS_TIMEZONE, CUSTOMER_PAYMENT_MODES, db_cursor
from app.stock import PRICE_MAX
from app.utils import date_field, decimal_field, id_field, json_body, optional_string_field, serialize

customer_payments_bp = Blueprint("customer_payments", __name__)


def _select(source="customer_payments"):
    return f"""
        SELECT p.id, p.customer_id, c.name AS customer_name, p.payment_date, p.amount, p.payment_mode,
               p.sale_id, p.sales_return_id, p.notes, p.created_at, p.created_by, u.username AS created_by_username
        FROM {source} p
        JOIN customers c ON c.id = p.customer_id
        JOIN users u ON u.id = p.created_by
    """


@customer_payments_bp.get("")
def list_payments():
    filters, params = [], []
    customer_id = request.args.get("customer_id", type=int)
    if customer_id:
        filters.append("p.customer_id = %s")
        params.append(customer_id)
    payment_mode = request.args.get("payment_mode")
    if payment_mode:
        if payment_mode not in CUSTOMER_PAYMENT_MODES:
            abort(400, f"'payment_mode' must be one of: {', '.join(CUSTOMER_PAYMENT_MODES)}")
        filters.append("p.payment_mode = %s")
        params.append(payment_mode)
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    with db_cursor() as cur:
        cur.execute(f"{_select()} {where} ORDER BY p.payment_date DESC, p.id DESC", params)
        return [serialize(r) for r in cur.fetchall()]


@customer_payments_bp.get("/<int:payment_id>")
def get_payment(payment_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE p.id = %s", (payment_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Payment not found")
    return serialize(row)


@customer_payments_bp.post("")
def create_payment():
    data = json_body()
    params = {
        "customer_id": id_field(data, "customer_id"),
        "amount": decimal_field(data, "amount", PRICE_MAX, 2),
        "payment_mode": data.get("payment_mode"),
        "date": date_field(data, "payment_date", required=False),
        "notes": optional_string_field(data, "notes", 300),
        "user_id": id_field(data, "created_by"),
        "tz": BUSINESS_TIMEZONE,
    }
    if params["amount"] == 0:
        abort(400, "'amount' must be greater than 0")
    if params["payment_mode"] not in CUSTOMER_PAYMENT_MODES:
        abort(400, f"'payment_mode' must be one of: {', '.join(CUSTOMER_PAYMENT_MODES)}")
    with db_cursor() as cur:
        cur.execute(
            """INSERT INTO customer_payments (customer_id, payment_date, amount, payment_mode, notes, created_by)
               VALUES (%(customer_id)s, COALESCE(%(date)s, (CURRENT_TIMESTAMP AT TIME ZONE %(tz)s)::date),
                       %(amount)s, %(payment_mode)s, %(notes)s, %(user_id)s)
               RETURNING id, payment_date""",
            params,
        )
        payment = cur.fetchone()
        cur.execute(
            """INSERT INTO customer_balances (customer_id, transaction_date, paid_amount, last_updated_by)
               VALUES (%(customer_id)s, %(payment_date)s, %(amount)s, %(user_id)s)
               ON CONFLICT (customer_id, transaction_date) DO UPDATE
               SET paid_amount = customer_balances.paid_amount + EXCLUDED.paid_amount,
                   last_updated = CURRENT_TIMESTAMP, last_updated_by = EXCLUDED.last_updated_by""",
            {**params, "payment_date": payment["payment_date"]},
        )
        cur.execute(f"{_select()} WHERE p.id = %s", (payment["id"],))
        row = cur.fetchone()
    return serialize(row), 201
