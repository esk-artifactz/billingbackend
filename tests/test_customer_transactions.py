from datetime import datetime, timedelta, timezone

import pytest

URL = "/api/customer-transactions"
BALANCES = "/api/customer-balances"
IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json

    def item(name, price):
        body = {"item_name": name, "purchase_price": price - 100, "selling_price": price, "mrp": price, "gst": 5,
                "stock": 50, "last_updated_by": user["id"]}
        return client.post("/api/items", json=body).json["id"]

    return {"user": user["id"], "customer": customer["id"], "lpg14": item("LPG 14kg", 900), "lpg5": item("LPG 5kg", 400)}


def _body(refs, **overrides):
    return {"customer_id": refs["customer"], "item_id": refs["lpg14"], "transaction_date": "2026-12-01",
            "last_updated_by": refs["user"], **overrides}


def _boxes(row):
    return row["item_name"], row["full_box_count"], row["empty_box_count"], row["total_box_count"]


def _amounts(row):
    return row["total_amount"], row["paid_amount"], row["balance_amount"]


def _sell(client, refs, lines, payment_mode="Cash", customer=True):
    body = {"created_by": refs["user"], "payment_mode": payment_mode,
            "items": [{"item_id": refs[name], "quantity": qty} for name, qty in lines]}
    if customer:
        body["customer_id"] = refs["customer"]
    return client.post("/api/sales", json=body).json


def test_create_get_update(client, refs):
    res = client.post(URL, json=_body(refs, empty_box_count=3))
    assert res.status_code == 201
    created = res.json
    assert created["customer_name"] == "Ravi" and created["item_id"] == refs["lpg14"]
    assert created["transaction_date"] == "2026-12-01"
    assert _boxes(created) == ("LPG 14kg", 0, 3, 3)
    assert "total_amount" not in created

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}?customer_id={refs['customer']}&item_id={refs['lpg14']}").json == [created]
    assert client.get(f"{URL}?item_id={refs['lpg5']}").json == []
    assert client.get(f"{URL}/{created['id']}").json == created

    res = client.put(f"{URL}/{created['id']}", json=_body(refs, item_id=refs["lpg5"], full_box_count=5, empty_box_count=2))
    assert res.status_code == 200
    assert _boxes(res.json) == ("LPG 5kg", 5, 2, 7)
    assert res.json["last_updated"] > created["last_updated"]


def test_one_row_per_customer_item_day(client, refs):
    client.post(URL, json=_body(refs))
    assert client.post(URL, json=_body(refs, item_id=refs["lpg5"])).status_code == 201
    res = client.post(URL, json=_body(refs))
    assert res.status_code == 409 and "item_id" in res.json["error"]


@pytest.mark.parametrize("field, table", [("customer_id", "customers"), ("item_id", "items")])
def test_unknown_references(client, refs, field, table):
    res = client.post(URL, json=_body(refs, **{field: 999}))
    assert res.status_code == 400 and table in res.json["error"]


def test_not_found(client, refs):
    assert client.get(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json=_body(refs, full_box_count=0, empty_box_count=0)).status_code == 404


def test_sales_update_item_boxes_and_customer_balance(client, refs):
    cash_sale = _sell(client, refs, [("lpg14", 2), ("lpg5", 1)])
    credit_sale = _sell(client, refs, [("lpg14", 3)], payment_mode="Credit")
    _sell(client, refs, [("lpg14", 4)], customer=False)
    assert (cash_sale["total_amount"], credit_sale["total_amount"]) == (2310, 2835)
    sale_date = datetime.fromisoformat(cash_sale["sale_time"]).astimezone(IST).date().isoformat()

    rows = client.get(URL).json
    assert {r["transaction_date"] for r in rows} == {sale_date}
    assert sorted(_boxes(r) for r in rows) == [("LPG 14kg", 5, 0, 5), ("LPG 5kg", 1, 0, 1)]

    balances = client.get(BALANCES).json
    assert [(b["customer_name"], b["transaction_date"]) for b in balances] == [("Ravi", sale_date)]
    assert _amounts(balances[0]) == (5145, 2310, 2835)

    assert client.delete(f"/api/sales/{cash_sale['id']}").status_code == 204
    assert sorted(_boxes(r) for r in client.get(URL).json) == [("LPG 14kg", 3, 0, 3), ("LPG 5kg", 0, 0, 0)]
    assert _amounts(client.get(BALANCES).json[0]) == (2835, 0, 2835)


def test_empty_return_adds_to_existing_row(client, refs):
    _sell(client, refs, [("lpg14", 5)])
    body = {"customer_id": refs["customer"], "item_id": refs["lpg14"], "empty_box_count": 2, "last_updated_by": refs["user"]}
    assert _boxes(client.post(f"{URL}/empty-return", json=body).json) == ("LPG 14kg", 5, 2, 7)
    res = client.post(f"{URL}/empty-return", json={**body, "empty_box_count": 1.5})
    assert res.status_code == 200 and _boxes(res.json) == ("LPG 14kg", 5, 3.5, 8.5)
    assert len(client.get(URL).json) == 1

    res = client.post(f"{URL}/empty-return", json={**body, "item_id": refs["lpg5"], "transaction_date": "2026-11-30"})
    assert res.json["transaction_date"] == "2026-11-30" and _boxes(res.json) == ("LPG 5kg", 0, 2, 2)


@pytest.mark.parametrize(
    "body",
    [
        {"item_id": 1, "empty_box_count": 1, "last_updated_by": 1},
        {"customer_id": 1, "empty_box_count": 1, "last_updated_by": 1},
        {"customer_id": 1, "item_id": 1, "last_updated_by": 1},
        {"customer_id": 1, "item_id": 1, "empty_box_count": 0, "last_updated_by": 1},
        {"customer_id": 1, "item_id": 1, "empty_box_count": 1},
        {"customer_id": 1, "item_id": 1, "empty_box_count": 1, "last_updated_by": 1, "transaction_date": "13/12/2026"},
    ],
)
def test_empty_return_validation(client, cursor, body):
    assert client.post(f"{URL}/empty-return", json=body).status_code == 400
    cursor.execute.assert_not_called()


def test_migrates_per_customer_table(test_schema, monkeypatch):
    from app.db import init_db

    monkeypatch.setattr("app.db.get_connection", test_schema)
    init_db()
    conn = test_schema()
    with conn, conn.cursor() as cur:
        cur.execute("DROP TABLE customer_payments, customer_transactions, customer_balances")
        cur.execute("ALTER TABLE items ADD COLUMN unit_id BIGINT REFERENCES configuration(id)")
        cur.execute("INSERT INTO users (username, full_name) VALUES ('admin', 'Admin') RETURNING id")
        user_id = cur.fetchone()[0]
        cur.execute("INSERT INTO customers (name, last_updated_by) VALUES ('Ravi', %s) RETURNING id", (user_id,))
        customer_id = cur.fetchone()[0]
        cur.execute("""
            CREATE TABLE customer_transactions (
                id BIGINT PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
                customer_id BIGINT NOT NULL REFERENCES customers(id),
                transaction_date DATE NOT NULL,
                full_box_count NUMERIC(12,3) NOT NULL DEFAULT 0,
                total_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
                paid_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
                last_updated TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_updated_by BIGINT NOT NULL REFERENCES users(id),
                UNIQUE (customer_id, transaction_date)
            )
        """)
        cur.execute(
            """INSERT INTO customer_transactions (customer_id, transaction_date, full_box_count, total_amount,
                                                  paid_amount, last_updated_by)
               VALUES (%s, '2026-12-01', 4, 1000, 400, %s)""",
            (customer_id, user_id),
        )
    init_db()
    init_db()
    with conn, conn.cursor() as cur:
        cur.execute("SELECT customer_id, transaction_date::text, total_amount, paid_amount, balance_amount FROM customer_balances")
        assert cur.fetchall() == [(customer_id, "2026-12-01", 1000, 400, 600)]
        cur.execute("SELECT full_box_count FROM customer_transactions_legacy")
        assert cur.fetchall() == [(4,)]
        cur.execute("""
            SELECT table_name, column_name FROM information_schema.columns
            WHERE table_schema = current_schema() AND column_name IN ('item_id', 'unit_id')
              AND table_name IN ('customer_transactions', 'items')
        """)
        assert cur.fetchall() == [("customer_transactions", "item_id")]
        cur.execute("TRUNCATE customer_balances, customers, users RESTART IDENTITY CASCADE")
        cur.execute("DROP TABLE customer_transactions_legacy")
    conn.close()


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"item_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "item_id": 1, "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "item_id": 1, "transaction_date": "2026-13-01", "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "item_id": 1, "transaction_date": "2026-12-01"}),
        ("post", URL, {"customer_id": 1, "item_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1,
                       "empty_box_count": -1}),
        ("put", f"{URL}/1", {"customer_id": 1, "item_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1,
                             "full_box_count": 1}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
