from datetime import date, timedelta

import pytest

URL = "/api/sales"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "cashier", "full_name": "Cashier", "password": "s3cret-pass"}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json

    def item(name, gst):
        body = {"item_name": name, "purchase_price": 50, "selling_price": 90, "mrp": 100,
                "gst": gst, "stock": 10, "last_updated_by": user["id"]}
        return client.post("/api/items", json=body).json["id"]

    return {"user": user["id"], "customer": customer["id"], "tea": item("Green Tea", 5), "sugar": item("Sugar", 12)}


def _stock(client, item_id):
    return client.get(f"/api/items/{item_id}").json["stock"]


def test_create_get_delete(client, refs):
    body = {"customer_id": refs["customer"], "payment_mode": "UPI", "created_by": refs["user"],
            "items": [{"item_id": refs["tea"], "quantity": 2},
                      {"item_id": refs["sugar"], "quantity": 1.5, "unit_price": 95, "gst": 18}]}
    res = client.post(URL, json=body)
    assert res.status_code == 201
    sale = res.json
    assert sale["customer_name"] == "Ravi" and sale["payment_mode"] == "UPI"
    assert sale["created_by_username"] == "cashier" and sale["sale_time"].endswith("+05:30")
    assert [(i["item_name"], i["quantity"], i["unit_price"], i["gst"], i["amount"]) for i in sale["items"]] == [
        ("Green Tea", 2, 90, 5, 180), ("Sugar", 1.5, 95, 18, 142.5)
    ]
    assert (sale["subtotal"], sale["gst_amount"], sale["total_amount"]) == (322.5, 34.65, 357.15)
    assert (_stock(client, refs["tea"]), _stock(client, refs["sugar"])) == (8, 8.5)

    today = date.fromisoformat(sale["sale_time"][:10])
    assert client.get(URL).json == {"from_date": str(today), "to_date": str(today), "count": 1,
                                    "total_amount": 357.15, "sales": [sale]}
    assert client.get(f"{URL}?from_date={today}&to_date={today}").json["sales"] == [sale]
    assert client.get(f"{URL}?from_date={today - timedelta(days=7)}").json["sales"] == [sale]
    empty = client.get(f"{URL}?to_date={today - timedelta(days=1)}").json
    assert (empty["count"], empty["total_amount"], empty["sales"]) == (0, 0, [])
    assert client.get(f"{URL}?from_date={today + timedelta(days=1)}&to_date={today + timedelta(days=2)}").json["sales"] == []
    assert client.get(f"{URL}/{sale['id']}").json == sale

    client.post(URL, json={"created_by": refs["user"], "items": [{"item_id": refs["tea"], "quantity": 1}]})
    listed = client.get(URL).json
    assert (listed["count"], listed["total_amount"]) == (2, 451.65)

    assert client.delete(f"{URL}/{sale['id']}").status_code == 204
    assert (_stock(client, refs["tea"]), _stock(client, refs["sugar"])) == (9, 10)
    assert client.get(f"{URL}/{sale['id']}").status_code == 404
    assert client.get(URL).json["total_amount"] == 94.5
    assert client.delete(f"{URL}/{sale['id']}").status_code == 404


def test_walk_in_sale_defaults_to_cash(client, refs):
    res = client.post(URL, json={"created_by": refs["user"], "items": [{"item_id": refs["tea"], "quantity": 1}]})
    assert res.status_code == 201
    assert res.json["customer_id"] is None and res.json["customer_name"] is None
    assert res.json["payment_mode"] == "Cash"


def test_credit_sale(client, refs):
    body = {"customer_id": refs["customer"], "payment_mode": "Credit", "created_by": refs["user"],
            "items": [{"item_id": refs["tea"], "quantity": 1}]}
    res = client.post(URL, json=body)
    assert res.status_code == 201
    assert res.json["payment_mode"] == "Credit" and res.json["customer_name"] == "Ravi"


def test_migrates_payment_mode_constraint(client, refs, test_schema):
    from app.db import init_db

    conn = test_schema()
    with conn, conn.cursor() as cur:
        cur.execute("""
            ALTER TABLE sales DROP CONSTRAINT sales_payment_mode_check,
                ADD CONSTRAINT sales_payment_mode_check CHECK (payment_mode IN ('Cash', 'Card', 'UPI'))
        """)
    conn.close()
    init_db()
    init_db()
    body = {"customer_id": refs["customer"], "payment_mode": "Credit", "created_by": refs["user"],
            "items": [{"item_id": refs["tea"], "quantity": 1}]}
    assert client.post(URL, json=body).status_code == 201


def test_insufficient_stock(client, refs):
    lines = [{"item_id": refs["tea"], "quantity": 1}, {"item_id": refs["sugar"], "quantity": 10.001}]
    res = client.post(URL, json={"created_by": refs["user"], "items": lines})
    assert res.status_code == 409 and "Sugar" in res.json["error"]
    assert client.get(URL).json["sales"] == []
    assert _stock(client, refs["tea"]) == 10


def test_price_above_mrp(client, refs):
    res = client.post(URL, json={"created_by": refs["user"], "items": [{"item_id": refs["tea"], "quantity": 1, "unit_price": 101}]})
    assert res.status_code == 400 and "Green Tea" in res.json["error"]
    assert client.get(URL).json["sales"] == []


@pytest.mark.parametrize("override, table", [({"customer_id": 999}, "customers"), ({"items": [{"item_id": 999, "quantity": 1}]}, "999")])
def test_unknown_references(client, refs, override, table):
    body = {"created_by": refs["user"], "items": [{"item_id": refs["tea"], "quantity": 1}], **override}
    res = client.post(URL, json=body)
    assert res.status_code == 400 and table in res.json["error"]
    assert _stock(client, refs["tea"]) == 10


LINE = {"item_id": 1, "quantity": 1}
VALID = {"created_by": 1, "items": [LINE]}


@pytest.mark.parametrize(
    "body",
    [
        None,
        {"items": [LINE]},
        {**VALID, "customer_id": "x"},
        {**VALID, "payment_mode": "Cheque"},
        {**VALID, "payment_mode": "Credit"},
        {**VALID, "payment_mode": "Credit", "customer_id": None},
        {**VALID, "items": []},
        {**VALID, "items": [{**LINE, "quantity": 0}]},
        {**VALID, "items": [{**LINE, "unit_price": -1}]},
        {**VALID, "items": [LINE, LINE]},
    ],
)
def test_validation(client, cursor, body):
    res = client.post(URL, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
