from decimal import Decimal

from flask import Blueprint, abort

from app.db import REFUND_MODES, db_cursor
from app.routes.customer_transactions import apply_sale_return
from app.stock import adjust_stock, bill_totals_sql, insert_lines, line_items, lock_items
from app.utils import id_field, json_body, optional_string_field, serialize

sales_returns_bp = Blueprint("sales_returns", __name__)

SELECT_RETURN = f"""
    SELECT r.id, r.sale_id, s.invoice_number AS sale_invoice_number, s.customer_id, c.name AS customer_name, r.refund_mode, r.reason, r.return_time,
           t.subtotal, t.gst_amount, t.subtotal + t.gst_amount AS total_amount, t.items,
           r.created_by, u.username AS created_by_username
    FROM sales_returns r
    JOIN sales s ON s.id = r.sale_id
    LEFT JOIN customers c ON c.id = s.customer_id
    JOIN users u ON u.id = r.created_by
    {bill_totals_sql("sales_return_items", "return_id", "r")}
"""


def _validate():
    data = json_body()
    refund_mode = data.get("refund_mode")
    if refund_mode not in REFUND_MODES:
        abort(400, f"'refund_mode' must be one of: {', '.join(REFUND_MODES)}")
    return {
        "sale_id": id_field(data, "sale_id"),
        "refund_mode": refund_mode,
        "reason": optional_string_field(data, "reason", 300),
        "created_by": id_field(data, "created_by"),
        "lines": [(item_id, quantity) for item_id, quantity, _, _ in line_items(data, price_required=False)],
    }


@sales_returns_bp.post("")
def create_sales_return():
    values = _validate()
    with db_cursor() as cur:
        cur.execute("SELECT id, customer_id FROM sales WHERE id = %s FOR UPDATE", (values["sale_id"],))
        sale = cur.fetchone()
        if not sale:
            abort(404, "Sale not found")
        if values["refund_mode"] == "Adjust" and sale["customer_id"] is None:
            abort(400, "'Adjust' refunds need a sale with a customer")

        cur.execute("SELECT item_id, quantity, unit_price, gst FROM sale_items WHERE sale_id = %s", (sale["id"],))
        sold = {r["item_id"]: r for r in cur.fetchall()}
        cur.execute(
            """SELECT l.item_id, SUM(l.quantity) AS quantity
               FROM sales_returns r JOIN sales_return_items l ON l.return_id = r.id
               WHERE r.sale_id = %s GROUP BY l.item_id""",
            (sale["id"],),
        )
        returned = {r["item_id"]: r["quantity"] for r in cur.fetchall()}
        for item_id, quantity in values["lines"]:
            if item_id not in sold:
                abort(400, f"Item {item_id} is not part of sale {sale['id']}")
            remaining = sold[item_id]["quantity"] - returned.get(item_id, Decimal(0))
            if quantity > remaining:
                abort(400, f"Cannot return {quantity} of item {item_id}; only {remaining} left to return")

        cur.execute(
            "INSERT INTO sales_returns (sale_id, refund_mode, reason, created_by) VALUES (%s, %s, %s, %s) RETURNING id",
            (sale["id"], values["refund_mode"], values["reason"], values["created_by"]),
        )
        return_id = cur.fetchone()["id"]
        lines = [(i, q, sold[i]["unit_price"], sold[i]["gst"]) for i, q in values["lines"]]
        insert_lines(cur, "sales_return_items", "return_id", return_id, lines)
        adjust_stock(cur, lock_items(cur, [i for i, _ in values["lines"]]), dict(values["lines"]), values["created_by"])

        cur.execute(f"{SELECT_RETURN} WHERE r.id = %s", (return_id,))
        row = cur.fetchone()
        apply_sale_return(cur, sale["id"], return_id, row["total_amount"], values["refund_mode"], values["created_by"])
    return serialize(row), 201
