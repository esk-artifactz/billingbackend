from datetime import datetime, timedelta, timezone

import pytest

URL = "/api/customer-transactions"
IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    unit = client.post("/api/configuration", json={"unit_name": "Cylinder", "unit": "cyl", "last_updated_by": user["id"]}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json
    item = client.post("/api/items", json={"item_name": "LPG 14kg", "unit_id": unit["id"], "purchase_price": 800,
                                           "selling_price": 900, "mrp": 950, "gst": 5, "stock": 50,
                                           "last_updated_by": user["id"]}).json
    return {"user": user["id"], "customer": customer["id"], "item": item["id"]}


def _body(refs, **overrides):
    return {"customer_id": refs["customer"], "transaction_date": "2026-12-01", "last_updated_by": refs["user"], **overrides}


def _full(refs, **overrides):
    return _body(refs, **{"full_box_count": 0, "empty_box_count": 0, "total_amount": 0, "paid_amount": 0, **overrides})


def _counts(row):
    return tuple(row[k] for k in ("full_box_count", "empty_box_count", "total_box_count",
                                  "total_amount", "paid_amount", "balance_amount"))


def _sell(client, refs, quantity, customer=True, payment_mode="Cash"):
    body = {"created_by": refs["user"], "payment_mode": payment_mode,
            "items": [{"item_id": refs["item"], "quantity": quantity}]}
    if customer:
        body["customer_id"] = refs["customer"]
    return client.post("/api/sales", json=body).json


def test_create_get_update(client, refs):
    res = client.post(URL, json=_body(refs, empty_box_count=3, total_amount=500))
    assert res.status_code == 201
    created = res.json
    assert created["customer_name"] == "Ravi" and created["transaction_date"] == "2026-12-01"
    assert _counts(created) == (0, 3, 3, 500, 0, 500)

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}?customer_id={refs['customer']}").json == [created]
    assert client.get(f"{URL}?customer_id=999").json == []
    assert client.get(f"{URL}/{created['id']}").json == created

    body = _full(refs, full_box_count=5, empty_box_count=2, total_amount=500, paid_amount=650.5)
    res = client.put(f"{URL}/{created['id']}", json=body)
    assert res.status_code == 200
    assert _counts(res.json) == (5, 2, 7, 500, 650.5, -150.5)
    assert res.json["last_updated"] > created["last_updated"]


def test_one_row_per_customer_per_day(client, refs):
    client.post(URL, json=_body(refs))
    res = client.post(URL, json=_body(refs))
    assert res.status_code == 409 and "transaction_date" in res.json["error"]


def test_not_found_and_unknown_customer(client, refs):
    assert client.get(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json=_full(refs)).status_code == 404
    res = client.post(URL, json=_body(refs, customer_id=999))
    assert res.status_code == 400 and "customers" in res.json["error"]


def test_sales_update_boxes_and_amounts(client, refs):
    cash_sale = _sell(client, refs, 2)
    credit_sale = _sell(client, refs, 3, payment_mode="Credit")
    _sell(client, refs, 4, customer=False)
    assert (cash_sale["total_amount"], credit_sale["total_amount"]) == (1890, 2835)

    rows = client.get(URL).json
    sale_date = datetime.fromisoformat(cash_sale["sale_time"]).astimezone(IST).date().isoformat()
    assert [(r["customer_id"], r["transaction_date"]) for r in rows] == [(refs["customer"], sale_date)]
    row = rows[0]
    assert _counts(row) == (5, 0, 5, 4725, 1890, 2835)

    body = _full(refs, transaction_date=sale_date, full_box_count=5, empty_box_count=4, total_amount=4725, paid_amount=2890)
    assert _counts(client.put(f"{URL}/{row['id']}", json=body).json) == (5, 4, 9, 4725, 2890, 1835)

    assert client.delete(f"/api/sales/{cash_sale['id']}").status_code == 204
    assert _counts(client.get(f"{URL}/{row['id']}").json) == (3, 4, 7, 2835, 1000, 1835)

    assert client.delete(f"/api/sales/{credit_sale['id']}").status_code == 204
    assert _counts(client.get(f"{URL}/{row['id']}").json) == (0, 4, 4, 0, 1000, -1000)


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"transaction_date": "2026-12-01", "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-13-01", "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01"}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "empty_box_count": -1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "full_box_count": "2"}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "paid_amount": -1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "total_amount": 1.005}),
        ("put", f"{URL}/1", {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "full_box_count": 1}),
        ("put", f"{URL}/1", {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "full_box_count": 1,
                             "empty_box_count": 0, "total_amount": 0}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
