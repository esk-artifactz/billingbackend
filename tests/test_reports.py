from datetime import date, timedelta

import pytest

URL = "/api/reports/sales"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    supplier = client.post("/api/suppliers", json={"name": "Assam Tea Co", "last_updated_by": user["id"]}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json

    def item(name, gst):
        body = {"item_name": name, "purchase_price": 50, "selling_price": 90, "mrp": 100, "gst": gst, "stock": 10,
                "last_updated_by": user["id"]}
        return client.post("/api/items", json=body).json["id"]

    return {"user": user["id"], "supplier": supplier["id"], "customer": customer["id"],
            "tea": item("Green Tea", 5), "sugar": item("Sugar", 12)}


def _purchase(client, refs, invoice, purchase_date, lines):
    body = {"supplier_id": refs["supplier"], "invoice_number": invoice, "purchase_date": purchase_date,
            "last_updated_by": refs["user"], "items": lines}
    return client.post("/api/purchases", json=body).json


def _sell(client, refs, lines, payment_mode, customer=False, **extra):
    body = {"created_by": refs["user"], "payment_mode": payment_mode, "items": lines,
            **({"customer_id": refs["customer"]} if customer else {}), **extra}
    return client.post("/api/sales", json=body).json


def test_sales_and_purchase_report(client, refs):
    cash = _sell(client, refs, [{"item_id": refs["tea"], "quantity": 2}], "Cash")
    today = cash["sale_time"][:10]
    credit = _sell(client, refs, [{"item_id": refs["tea"], "quantity": 1}, {"item_id": refs["sugar"], "quantity": 3}], "Credit", customer=True, round_off=0.1)
    assert (credit["round_off"], credit["total_amount"]) == (0.1, 397)
    invoice = _purchase(client, refs, "INV-1", today, [{"item_id": refs["tea"], "quantity": 10, "unit_price": 50},
                                                        {"item_id": refs["sugar"], "quantity": 5, "unit_price": 40}])
    _purchase(client, refs, "INV-OLD", "2026-01-01", [{"item_id": refs["tea"], "quantity": 1, "unit_price": 1}])
    driver = client.post("/api/employees", json={"name": "Murugan", "last_updated_by": refs["user"]}).json["id"]

    def expense(**body):
        return client.post("/api/expenses", json={"employee_id": driver, "last_updated_by": refs["user"], **body}).json

    fuel = expense(expense_date=today, category="Fuel", amount=100)
    tea = expense(expense_date=today, category="Tea/Coffee", amount=60.5)
    expense(expense_date="2026-01-01", category="Fuel", amount=999)

    res = client.get(f"{URL}?from_date={today}&to_date={today}")
    assert res.status_code == 200
    report = res.json
    assert (report["from_date"], report["to_date"]) == (today, today)
    assert report["summary"] == {"sales_total": 586, "purchase_total": 749, "difference": -163,
                                 "expense_total": 160.5, "net_amount": -323.5}
    assert report["expenses"] == {
        "count": 2, "total_amount": 160.5,
        "by_category": [{"category_id": fuel["category_id"], "category": "Fuel", "count": 1, "total_amount": 100},
                        {"category_id": tea["category_id"], "category": "Tea/Coffee", "count": 1, "total_amount": 60.5}],
        "by_employee": [{"employee_id": driver, "employee_name": "Murugan", "count": 2, "total_amount": 160.5}],
        "expenses": [fuel, tea],
    }

    sales = report["sales"]
    assert (sales["count"], sales["subtotal"], sales["gst_amount"], sales["round_off"], sales["total_amount"]) == (2, 540, 45.9, 0.1, 586)
    assert sales["by_payment_mode"] == {
        "Cash": {"count": 1, "total_amount": 189}, "Card": {"count": 0, "total_amount": 0},
        "UPI": {"count": 0, "total_amount": 0}, "Credit": {"count": 1, "total_amount": 397},
    }
    assert sales["by_date"] == [{"date": today, "count": 2, "subtotal": 540, "gst_amount": 45.9, "round_off": 0.1, "total_amount": 586}]
    assert sales["invoices"] == [cash, credit]

    purchases = report["purchases"]
    assert (purchases["count"], purchases["subtotal"], purchases["gst_amount"], purchases["total_amount"]) == (1, 700, 49, 749)
    assert purchases["invoices"] == [invoice]
    assert purchases["by_date"] == [{"date": today, "count": 1, "subtotal": 700, "gst_amount": 49, "total_amount": 749}]

    assert [(i["item_name"], i["purchased_quantity"], i["purchased_amount"], i["purchased_total_amount"],
             i["sold_quantity"], i["sold_amount"], i["sold_total_amount"], i["current_stock"]) for i in report["items"]] == [
        ("Green Tea", 10, 500, 525, 3, 270, 283.5, 18),
        ("Sugar", 5, 200, 224, 3, 270, 302.4, 12),
    ]


def test_report_outside_range_is_empty(client, refs):
    sale = _sell(client, refs, [{"item_id": refs["tea"], "quantity": 1}], "UPI")
    _purchase(client, refs, "INV-OLD", "2026-01-01", [{"item_id": refs["tea"], "quantity": 1, "unit_price": 1}])
    yesterday = date.fromisoformat(sale["sale_time"][:10]) - timedelta(days=1)

    report = client.get(f"{URL}?from_date=2026-02-01&to_date={yesterday}").json
    assert report["summary"] == {"sales_total": 0, "purchase_total": 0, "difference": 0, "expense_total": 0, "net_amount": 0}
    assert report["expenses"] == {"count": 0, "total_amount": 0, "by_category": [], "by_employee": [], "expenses": []}
    assert report["sales"]["count"] == 0 and report["purchases"]["invoices"] == [] and report["items"] == []
    assert report["sales"]["invoices"] == [] and report["sales"]["by_date"] == [] and report["purchases"]["by_date"] == []

    report = client.get(f"{URL}?from_date=2026-01-01&to_date=2026-01-01").json
    assert report["sales"]["count"] == 0 and report["purchases"]["count"] == 1
    assert [(i["item_name"], i["purchased_quantity"], i["sold_quantity"]) for i in report["items"]] == [("Green Tea", 1, 0)]


@pytest.mark.parametrize("query", ["from_date=2026-12-05&to_date=2026-12-01", "from_date=01-12-2026"])
def test_invalid_range(client, cursor, query):
    assert client.get(f"{URL}?{query}").status_code == 400
    cursor.execute.assert_not_called()
