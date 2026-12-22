from flask import Blueprint, abort, request

from app.db import db_cursor
from app.utils import id_field, json_body, serialize, string_field

expense_categories_bp = Blueprint("expense_categories", __name__)

COLUMNS = "id, name, active, last_updated, last_updated_by"


@expense_categories_bp.get("")
def list_categories():
    where = "" if request.args.get("include_inactive") == "true" else "WHERE active"
    with db_cursor() as cur:
        cur.execute(f"SELECT {COLUMNS} FROM expense_categories {where} ORDER BY lower(name)")
        return [serialize(r) for r in cur.fetchall()]


@expense_categories_bp.post("")
def create_category():
    data = json_body()
    name, user_id = string_field(data, "name", 50), id_field(data, "last_updated_by")
    with db_cursor() as cur:
        cur.execute(
            f"""INSERT INTO expense_categories (name, last_updated_by) VALUES (%(name)s, %(user_id)s)
                ON CONFLICT ((lower(name))) DO UPDATE
                SET name = EXCLUDED.name, active = TRUE, last_updated = CURRENT_TIMESTAMP,
                    last_updated_by = EXCLUDED.last_updated_by
                WHERE NOT expense_categories.active
                RETURNING {COLUMNS}""",
            {"name": name, "user_id": user_id},
        )
        row = cur.fetchone()
    if not row:
        abort(409, f"Expense category '{name}' already exists")
    return serialize(row), 201


@expense_categories_bp.delete("/<int:category_id>")
def delete_category(category_id):
    with db_cursor() as cur:
        cur.execute(
            "UPDATE expense_categories SET active = FALSE, last_updated = CURRENT_TIMESTAMP WHERE id = %s RETURNING id",
            (category_id,),
        )
        deleted = cur.fetchone()
    if not deleted:
        abort(404, "Expense category not found")
    return "", 204
