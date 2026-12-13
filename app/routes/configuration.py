from flask import Blueprint, abort

from app.db import db_cursor
from app.utils import bool_field, id_field, json_body, serialize, string_field

configuration_bp = Blueprint("configuration", __name__)


def _select(source="configuration"):
    return f"""
        SELECT c.id, c.unit_name, c.unit, c.active, c.last_updated, c.last_updated_by,
               u.username AS last_updated_by_username
        FROM {source} c JOIN users u ON u.id = c.last_updated_by
    """


def _validate(require_active):
    data = json_body()
    return (
        string_field(data, "unit_name", 150),
        string_field(data, "unit", 20),
        bool_field(data, "active", default=None if require_active else True),
        id_field(data, "last_updated_by"),
    )


@configuration_bp.get("")
def list_configurations():
    with db_cursor() as cur:
        cur.execute(f"{_select()} ORDER BY c.id")
        return [serialize(r) for r in cur.fetchall()]


@configuration_bp.get("/<int:config_id>")
def get_configuration(config_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE c.id = %s", (config_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Configuration not found")
    return serialize(row)


@configuration_bp.post("")
def create_configuration():
    values = _validate(require_active=False)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO configuration (unit_name, unit, active, last_updated_by)
                    VALUES (%s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@configuration_bp.put("/<int:config_id>")
def update_configuration(config_id):
    values = _validate(require_active=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE configuration
                    SET unit_name = %s, unit = %s, active = %s, last_updated_by = %s,
                        last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, config_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Configuration not found")
    return serialize(row)
