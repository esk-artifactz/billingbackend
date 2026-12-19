import pytest

URL = "/api/expenses"


@pytest.fixture
def user(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json["id"]


def _expense(user, **overrides):
    return {"expense_date": "2026-12-10", "category": "Fuel", "amount": 1500, "last_updated_by": user, **overrides}


def test_create_get_update_delete(client, user):
    res = client.post(URL, json=_expense(user, category=" Fuel ", description=" Diesel for TN-01 "))
    assert res.status_code == 201
    created = res.json
    assert (created["expense_date"], created["category"], created["amount"], created["payment_mode"]) == ("2026-12-10", "Fuel", 1500, "Cash")
    assert created["description"] == "Diesel for TN-01" and created["last_updated_by_username"] == "admin"
    assert created["last_updated"].endswith("+05:30")
    assert client.get(f"{URL}/{created['id']}").json == created

    res = client.put(f"{URL}/{created['id']}", json=_expense(user, category="Vehicle FC", amount=2500.5, payment_mode="UPI"))
    assert res.status_code == 200
    updated = res.json
    assert (updated["category"], updated["amount"], updated["payment_mode"], updated["description"]) == ("Vehicle FC", 2500.5, "UPI", None)
    assert updated["last_updated"] > created["last_updated"]

    assert client.delete(f"{URL}/{created['id']}").status_code == 204
    assert client.get(f"{URL}/{created['id']}").status_code == 404
    assert client.delete(f"{URL}/{created['id']}").status_code == 404
    assert client.put(f"{URL}/{created['id']}", json=_expense(user)).status_code == 404


def test_list_by_date_range_with_totals(client, user):
    client.post(URL, json=_expense(user, expense_date="2026-12-01", category="Tea/Coffee", amount=120))
    client.post(URL, json=_expense(user, expense_date="2026-12-05", category="Fuel", amount=1500))
    client.post(URL, json=_expense(user, expense_date="2026-12-06", category="Fuel", amount=800.25))
    client.post(URL, json=_expense(user, expense_date="2026-11-30", category="Fuel", amount=999))

    result = client.get(f"{URL}?from_date=2026-12-01&to_date=2026-12-31").json
    assert (result["from_date"], result["to_date"], result["count"], result["total_amount"]) == ("2026-12-01", "2026-12-31", 3, 2420.25)
    assert result["by_category"] == [{"category": "Fuel", "count": 2, "total_amount": 2300.25},
                                     {"category": "Tea/Coffee", "count": 1, "total_amount": 120}]
    assert [e["expense_date"] for e in result["expenses"]] == ["2026-12-01", "2026-12-05", "2026-12-06"]

    empty = client.get(f"{URL}?from_date=2026-12-02&to_date=2026-12-04").json
    assert (empty["count"], empty["total_amount"], empty["by_category"], empty["expenses"]) == (0, 0, [], [])


def test_defaults_to_today(client, user):
    created = client.post(URL, json={"category": "Tea/Coffee", "amount": 60, "last_updated_by": user}).json
    assert created["expense_date"] == created["last_updated"][:10]
    assert [e["id"] for e in client.get(URL).json["expenses"]] == [created["id"]]


def test_categories(client, user):
    client.post(URL, json=_expense(user, category="Toll"))
    categories = client.get(f"{URL}/categories").json
    assert "Toll" in categories and "Fuel" in categories and "Vehicle FC" in categories
    assert categories == sorted(categories, key=str.lower)


def test_unknown_user(client, user):
    res = client.post(URL, json=_expense(user, last_updated_by=999))
    assert res.status_code == 400 and "users" in res.json["error"]


VALID = {"category": "Fuel", "amount": 100, "last_updated_by": 1}


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {k: v for k, v in VALID.items() if k != "category"}),
        ("post", URL, {**VALID, "category": "  "}),
        ("post", URL, {**VALID, "category": "x" * 51}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "amount"}),
        ("post", URL, {**VALID, "amount": 0}),
        ("post", URL, {**VALID, "amount": -5}),
        ("post", URL, {**VALID, "amount": "100"}),
        ("post", URL, {**VALID, "amount": 1.001}),
        ("post", URL, {**VALID, "payment_mode": "Credit"}),
        ("post", URL, {**VALID, "expense_date": "10-12-2026"}),
        ("post", URL, {**VALID, "description": 5}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "last_updated_by"}),
        ("put", f"{URL}/1", {**VALID, "amount": 0}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400 and "error" in res.json
    cursor.execute.assert_not_called()


def test_invalid_range(client, cursor):
    assert client.get(f"{URL}?from_date=2026-12-05&to_date=2026-12-01").status_code == 400
    cursor.execute.assert_not_called()
