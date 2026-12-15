import pytest

URL = "/api/customer-payments"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json

    def item(name, price):
        body = {"item_name": name, "purchase_price": price - 100, "selling_price": price, "mrp": price, "gst": 5,
                "stock": 50, "last_updated_by": user["id"]}
        return client.post("/api/items", json=body).json["id"]

    return {"user": user["id"], "customer": customer["id"], "lpg14": item("LPG 14kg", 900), "lpg5": item("LPG 5kg", 400)}


def _sell(client, refs, lines, payment_mode):
    body = {"customer_id": refs["customer"], "created_by": refs["user"], "payment_mode": payment_mode,
            "items": [{"item_id": refs[name], "quantity": qty} for name, qty in lines]}
    return client.post("/api/sales", json=body).json


def test_payment_updates_balance(client, refs):
    res = client.post(URL, json={"customer_id": refs["customer"], "amount": 500, "payment_mode": "Bank",
                                 "payment_date": "2026-12-01", "notes": " NEFT ref 123 ", "created_by": refs["user"]})
    assert res.status_code == 201
    payment = res.json
    assert (payment["customer_name"], payment["amount"], payment["payment_mode"]) == ("Ravi", 500, "Bank")
    assert payment["payment_date"] == "2026-12-01" and payment["notes"] == "NEFT ref 123" and payment["sale_id"] is None
    assert payment["created_at"].endswith("+05:30")
    assert client.get(f"{URL}/{payment['id']}").json == payment

    balance = client.get(f"/api/customer-balances?customer_id={refs['customer']}").json
    assert [(b["transaction_date"], b["total_amount"], b["paid_amount"], b["balance_amount"]) for b in balance] == [
        ("2026-12-01", 0, 500, -500)
    ]


def test_history_and_summary(client, refs):
    upi_sale = _sell(client, refs, [("lpg14", 2), ("lpg5", 1)], "UPI")
    _sell(client, refs, [("lpg14", 3)], "Credit")
    client.post(URL, json={"customer_id": refs["customer"], "amount": 1000, "payment_mode": "Cash", "created_by": refs["user"]})
    client.post("/api/customer-transactions/empty-return",
                json={"customer_id": refs["customer"], "item_id": refs["lpg14"], "empty_box_count": 4, "last_updated_by": refs["user"]})

    history = client.get(f"{URL}?customer_id={refs['customer']}").json
    assert [(p["payment_mode"], p["amount"], p["sale_id"]) for p in history] == [("Cash", 1000, None), ("UPI", 2310, upi_sale["id"])]
    assert [p["payment_mode"] for p in client.get(f"{URL}?customer_id={refs['customer']}&payment_mode=UPI").json] == ["UPI"]

    summary = client.get(f"/api/customers/{refs['customer']}/summary").json
    assert summary["customer_name"] == "Ravi"
    assert (summary["total_amount"], summary["paid_amount"], summary["pending_amount"]) == (5145, 3310, 1835)
    assert [(i["item_name"], i["full_box_count"], i["empty_box_count"], i["total_box_count"], i["pending_empty_count"])
            for i in summary["items"]] == [("LPG 14kg", 5, 4, 9, 1), ("LPG 5kg", 1, 0, 1, 1)]
    assert summary["cylinders"] == {"full_box_count": 6, "empty_box_count": 4, "total_box_count": 10, "pending_empty_count": 2}
    assert summary["payments_by_mode"] == {"Cash": 1000, "UPI": 2310, "Bank": 0, "Card": 0}

    assert client.delete(f"/api/sales/{upi_sale['id']}").status_code == 204
    assert [p["payment_mode"] for p in client.get(URL).json] == ["Cash"]
    summary = client.get(f"/api/customers/{refs['customer']}/summary").json
    assert (summary["total_amount"], summary["paid_amount"], summary["pending_amount"]) == (2835, 1000, 1835)


def test_summary_empty_and_not_found(client, refs):
    summary = client.get(f"/api/customers/{refs['customer']}/summary").json
    assert (summary["total_amount"], summary["paid_amount"], summary["pending_amount"]) == (0, 0, 0)
    assert summary["items"] == [] and summary["cylinders"]["pending_empty_count"] == 0
    assert client.get("/api/customers/999/summary").status_code == 404


def test_payment_not_found_and_unknown_customer(client, refs):
    assert client.get(f"{URL}/999").status_code == 404
    res = client.post(URL, json={"customer_id": 999, "amount": 1, "payment_mode": "Cash", "created_by": refs["user"]})
    assert res.status_code == 400 and "customers" in res.json["error"]


VALID = {"customer_id": 1, "amount": 100, "payment_mode": "Cash", "created_by": 1}


@pytest.mark.parametrize(
    "body",
    [
        None,
        {k: v for k, v in VALID.items() if k != "customer_id"},
        {k: v for k, v in VALID.items() if k != "amount"},
        {k: v for k, v in VALID.items() if k != "payment_mode"},
        {k: v for k, v in VALID.items() if k != "created_by"},
        {**VALID, "amount": 0},
        {**VALID, "amount": 1.001},
        {**VALID, "payment_mode": "Cheque"},
        {**VALID, "payment_mode": "Credit"},
        {**VALID, "payment_date": "2026-02-30"},
        {**VALID, "notes": 123},
    ],
)
def test_validation(client, cursor, body):
    res = client.post(URL, json=body)
    assert res.status_code == 400 and "error" in res.json
    cursor.execute.assert_not_called()


def test_invalid_history_filter(client, cursor):
    assert client.get(f"{URL}?payment_mode=Cheque").status_code == 400
    cursor.execute.assert_not_called()
