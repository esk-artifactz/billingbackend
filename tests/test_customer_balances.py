import pytest

URL = "/api/customer-balances"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json
    return {"user": user["id"], "customer": customer["id"]}


def _body(refs, **overrides):
    return {"customer_id": refs["customer"], "transaction_date": "2026-12-01", "last_updated_by": refs["user"], **overrides}


def _amounts(row):
    return row["total_amount"], row["paid_amount"], row["balance_amount"]


def test_create_get_update(client, refs):
    res = client.post(URL, json=_body(refs, total_amount=500))
    assert res.status_code == 201
    created = res.json
    assert created["customer_name"] == "Ravi" and created["transaction_date"] == "2026-12-01"
    assert _amounts(created) == (500, 0, 500)

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}?customer_id={refs['customer']}").json == [created]
    assert client.get(f"{URL}?customer_id=999").json == []
    assert client.get(f"{URL}/{created['id']}").json == created

    res = client.put(f"{URL}/{created['id']}", json=_body(refs, total_amount=500, paid_amount=650.5))
    assert res.status_code == 200
    assert _amounts(res.json) == (500, 650.5, -150.5)
    assert res.json["last_updated"] > created["last_updated"]


def test_one_row_per_customer_per_day(client, refs):
    client.post(URL, json=_body(refs))
    res = client.post(URL, json=_body(refs))
    assert res.status_code == 409 and "transaction_date" in res.json["error"]


def test_not_found_and_unknown_customer(client, refs):
    assert client.get(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json=_body(refs, total_amount=0, paid_amount=0)).status_code == 404
    res = client.post(URL, json=_body(refs, customer_id=999))
    assert res.status_code == 400 and "customers" in res.json["error"]


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"transaction_date": "2026-12-01", "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "last_updated_by": 1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01"}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "paid_amount": -1}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "total_amount": 1.005}),
        ("post", URL, {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "total_amount": "5"}),
        ("put", f"{URL}/1", {"customer_id": 1, "transaction_date": "2026-12-01", "last_updated_by": 1, "total_amount": 0}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
