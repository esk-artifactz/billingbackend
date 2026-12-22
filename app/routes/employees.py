from flask import Blueprint, abort, request

from app.db import db_cursor
from app.utils import bool_field, id_field, json_body, optional_string_field, serialize, string_field

employees_bp = Blueprint("employees", __name__)


def _select(source="employees"):
    return f"""
        SELECT e.id, e.name, e.phone, e.designation, e.active, e.last_updated, e.last_updated_by,
               u.username AS last_updated_by_username
        FROM {source} e JOIN users u ON u.id = e.last_updated_by
    """


def _validate(is_update):
    data = json_body()
    return (
        string_field(data, "name", 150),
        optional_string_field(data, "phone", 20),
        optional_string_field(data, "designation", 100),
        bool_field(data, "active", default=None if is_update else True),
        id_field(data, "last_updated_by"),
    )


@employees_bp.get("")
def list_employees():
    where = "" if request.args.get("include_inactive") == "true" else "WHERE e.active"
    with db_cursor() as cur:
        cur.execute(f"{_select()} {where} ORDER BY e.name, e.id")
        return [serialize(r) for r in cur.fetchall()]


@employees_bp.get("/<int:employee_id>")
def get_employee(employee_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE e.id = %s", (employee_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Employee not found")
    return serialize(row)


@employees_bp.post("")
def create_employee():
    values = _validate(is_update=False)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO employees (name, phone, designation, active, last_updated_by)
                    VALUES (%s, %s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@employees_bp.put("/<int:employee_id>")
def update_employee(employee_id):
    values = _validate(is_update=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE employees
                    SET name = %s, phone = %s, designation = %s, active = %s, last_updated_by = %s,
                        last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, employee_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Employee not found")
    return serialize(row)


@employees_bp.delete("/<int:employee_id>")
def delete_employee(employee_id):
    with db_cursor() as cur:
        cur.execute(
            "UPDATE employees SET active = FALSE, last_updated = CURRENT_TIMESTAMP WHERE id = %s RETURNING id",
            (employee_id,),
        )
        deleted = cur.fetchone()
    if not deleted:
        abort(404, "Employee not found")
    return "", 204
