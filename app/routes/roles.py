from flask import Blueprint, abort

from app.db import db_cursor
from app.utils import bool_field, json_body, serialize, string_field

roles_bp = Blueprint("roles", __name__)

COLUMNS = "id, name, active, last_updated"


def _validate(require_active):
    data = json_body()
    return (
        string_field(data, "name", 50),
        bool_field(data, "active", default=None if require_active else True),
    )


@roles_bp.get("")
def list_roles():
    with db_cursor() as cur:
        cur.execute(f"SELECT {COLUMNS} FROM roles ORDER BY id")
        return [serialize(r) for r in cur.fetchall()]


@roles_bp.get("/<int:role_id>")
def get_role(role_id):
    with db_cursor() as cur:
        cur.execute(f"SELECT {COLUMNS} FROM roles WHERE id = %s", (role_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Role not found")
    return serialize(row)


@roles_bp.post("")
def create_role():
    values = _validate(require_active=False)
    with db_cursor() as cur:
        cur.execute(f"INSERT INTO roles (name, active) VALUES (%s, %s) RETURNING {COLUMNS}", values)
        row = cur.fetchone()
    return serialize(row), 201


@roles_bp.put("/<int:role_id>")
def update_role(role_id):
    values = _validate(require_active=True)
    with db_cursor() as cur:
        cur.execute(
            f"""UPDATE roles SET name = %s, active = %s, last_updated = CURRENT_TIMESTAMP
                WHERE id = %s RETURNING {COLUMNS}""",
            (*values, role_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Role not found")
    return serialize(row)
