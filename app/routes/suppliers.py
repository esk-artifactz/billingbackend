import re

from flask import Blueprint, abort

from app.db import db_cursor
from app.utils import bool_field, id_field, json_body, optional_string_field, serialize, string_field

suppliers_bp = Blueprint("suppliers", __name__)

GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def _select(source="suppliers"):
    return f"""
        SELECT s.id, s.name, s.phone, s.gstin, s.address, s.active, s.last_updated, s.last_updated_by,
               u.username AS last_updated_by_username
        FROM {source} s JOIN users u ON u.id = s.last_updated_by
    """


def _validate(require_active):
    data = json_body()
    gstin = optional_string_field(data, "gstin", 15)
    if gstin:
        gstin = gstin.upper()
        if not GSTIN_PATTERN.match(gstin):
            abort(400, "'gstin' must be a valid 15-character GSTIN")
    return (
        string_field(data, "name", 150),
        optional_string_field(data, "phone", 20),
        gstin,
        optional_string_field(data, "address", 300),
        bool_field(data, "active", default=None if require_active else True),
        id_field(data, "last_updated_by"),
    )


@suppliers_bp.get("")
def list_suppliers():
    with db_cursor() as cur:
        cur.execute(f"{_select()} ORDER BY s.id")
        return [serialize(r) for r in cur.fetchall()]


@suppliers_bp.get("/<int:supplier_id>")
def get_supplier(supplier_id):
    with db_cursor() as cur:
        cur.execute(f"{_select()} WHERE s.id = %s", (supplier_id,))
        row = cur.fetchone()
    if not row:
        abort(404, "Supplier not found")
    return serialize(row)


@suppliers_bp.post("")
def create_supplier():
    values = _validate(require_active=False)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH ins AS (
                    INSERT INTO suppliers (name, phone, gstin, address, active, last_updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING *
                ) {_select("ins")}""",
            values,
        )
        row = cur.fetchone()
    return serialize(row), 201


@suppliers_bp.put("/<int:supplier_id>")
def update_supplier(supplier_id):
    values = _validate(require_active=True)
    with db_cursor() as cur:
        cur.execute(
            f"""WITH upd AS (
                    UPDATE suppliers
                    SET name = %s, phone = %s, gstin = %s, address = %s, active = %s, last_updated_by = %s,
                        last_updated = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *
                ) {_select("upd")}""",
            (*values, supplier_id),
        )
        row = cur.fetchone()
    if not row:
        abort(404, "Supplier not found")
    return serialize(row)
