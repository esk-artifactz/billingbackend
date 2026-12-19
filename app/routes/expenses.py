from decimal import Decimal

from flask import Blueprint, abort

from app.db import BUSINESS_TIMEZONE, CUSTOMER_PAYMENT_MODES, db_cursor
from app.stock import PRICE_MAX
from app.utils import (date_field, date_range_args, decimal_field, id_field, json_body, optional_string_field,
                       serialize, string_field)

expenses_bp = Blueprint("expenses", __name__)

DEFAULT_CATEGORIES = ("Fuel", "Tea/Coffee", "Vehicle FC", "Vehicle Maintenance", "Salary", "Rent", "Electricity",
                      "Miscellaneous")


def _select(source="expenses"):
    return f"""
        SELECT e.id, e.expense_date, e.category, e.amount, e.payment_mode, e.description,
               e.last_updated, e.last_updated_by, u.username AS last_updated_by_username
        FROM {source} e JOIN users u ON u.id = e.last_updated_by
    """


def _validate():
    data = json_body()
    amount = decimal_field(data, "amount", PRICE_MAX, 2)
    if amount == 0:
        abort(400, "'amount' must be greater than 0")
    payment_mode = data.get("payment_mode", "Cash")
    if payment_mode not in CUSTOMER_PAYMENT_MODES:
        abort(400, f"'payment_mode' must be one of: {', '.join(CUSTOMER_PAYMENT_MODES)}")
    return {
        "date": date_field(data, "expense_date", required=False),
        "category": string_field(data, "category", 50),
        "amount": amount,
        "payment_mode": payment_mode,
        "description": optional_string_field(data, "description", 300),
        "user_id": id_field(data, "last_updated_by"),
        "tz": BUSINESS_TIMEZONE,
    }


EXPENSE_DATE = "COALESCE(%(date)s, (CURRENT_TIMESTAMP AT TIME ZONE %(tz)s)::date)"


def expense_summary(cur, from_date, to_date):
    cur.execute(f"{_select()} WHERE e.expense_date BETWEEN %s AND %s ORDER BY e.expense_date, e.id",
                (from_date, to_date))
    rows = cur.fetchall()
    categories = {}
    for row in rows:
        entry = categories.setdefault(row["category"], {"category": row["category"], "count": 0, "total_amount": Decimal(0)})
        entry["count"] += 1
        entry["total_amount"] += row["amount"]
    return {
        "count": len(rows),
        "total_amount": sum((r["amount"] for r in rows), Decimal(0)),
        "by_category": [serialize(c) for c in sorted(categories.values(), key=lambda c: -c["total_amount"])],
        "expenses": [serialize(r) for r in rows],
    }


@expenses_bp.get("")
def list_expenses():
    from_date, to_date = date_range_args()
    with db_cursor() as cur:
        summary = expense_summary(cur, from_date, to_date)
    return {"from_date": from_date.isoformat(), "to_date": to_date.isoformat(), **serialize(summary)}


@expenses_bp.get("/categories")
def list_categories():
    with db_cursor() as cur:
        cur.execute("SELECT DISTINCT category FROM expenses")
        used = {r["category"] for r in cur.fetchall()}
    return sorted(used | set(DEFAULT_CATEGORIES), key=str.lower)


@expenses_bp.get("/<int:expense_id>")
def get_expense(expense_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE e.id = %s", (expense_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Expense not found")
    return serialize(row)


@expenses_bp.post("")
def create_expense():
    params = _validate()
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO expenses (expense_date, category, amount, payment_mode, description, last_updated_by)
                    VALUES ({EXPENSE_DATE}, %(category)s, %(amount)s, %(payment_mode)s, %(description)s, %(user_id)s)
                    RETURNING *
                ) {_select("ins")}""",
            params,
        )
        row = cur.fetchone()
    return serialize(row), 201


@expenses_bp.put("/<int:expense_id>")
def update_expense(expense_id):
    params = {**_validate(), "id": expense_id}
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE expenses
                    SET expense_date = {EXPENSE_DATE}, category = %(category)s, amount = %(amount)s,
                        payment_mode = %(payment_mode)s, description = %(description)s,
                        last_updated_by = %(user_id)s, last_updated = CURRENT_TIMESTAMP
                    WHERE id = %(id)s RETURNING *
                ) {_select("upd")}""",
            params,
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Expense not found")
    return serialize(row)


@expenses_bp.delete("/<int:expense_id>")
def delete_expense(expense_id):
    with db_cursor() as cur:
        cur.execute("DELETE FROM expenses WHERE id = %s RETURNING id", (expense_id,))
        deleted = cur.fetchone()
    if not deleted:
        abort(404, "Expense not found")
    return "", 204
