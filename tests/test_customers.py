import pytest

URL = "/api/customers"


@pytest.fixture
def admin(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json


def test_create_get_delete(client, admin):
    body = {"name": " Ravi ", "phone": "9876543210", "email": "ravi@example.com", "gstin": "29abcde1234f1z5",
            "last_updated_by": admin["id"]}
    res = client.post(URL, json=body)
    assert res.status_code == 201
    created = res.json
    assert created["name"] == "Ravi" and created["gstin"] == "29ABCDE1234F1Z5"
    assert created["address"] is None and created["last_updated_by_username"] == "admin"
    assert (created["has_deposit"], created["deposit_amount"]) == (False, 0)

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created

    assert client.delete(f"{URL}/{created['id']}").status_code == 204
    assert client.get(f"{URL}/{created['id']}").status_code == 404
    assert client.delete(f"{URL}/{created['id']}").status_code == 404


def test_create_with_deposit_and_edit(client, admin):
    body = {"name": "Ravi", "phone": "9876543210", "has_deposit": True, "deposit_amount": 2500,
            "last_updated_by": admin["id"]}
    created = client.post(URL, json=body).json
    assert (created["has_deposit"], created["deposit_amount"]) == (True, 2500)

    update = {"name": " Ravi Kumar ", "phone": "9876500000", "email": "ravi@example.com", "address": "Chennai",
              "has_deposit": True, "deposit_amount": 3000.5, "last_updated_by": admin["id"]}
    res = client.put(f"{URL}/{created['id']}", json=update)
    assert res.status_code == 200
    updated = res.json
    assert (updated["name"], updated["phone"], updated["email"], updated["address"]) == (
        "Ravi Kumar", "9876500000", "ravi@example.com", "Chennai")
    assert (updated["has_deposit"], updated["deposit_amount"]) == (True, 3000.5)
    assert updated["last_updated"] > created["last_updated"]
    assert client.get(f"{URL}/{created['id']}").json == updated

    res = client.put(f"{URL}/{created['id']}", json={"name": "Ravi Kumar", "has_deposit": False, "last_updated_by": admin["id"]})
    assert (res.json["has_deposit"], res.json["deposit_amount"], res.json["phone"]) == (False, 0, None)

    summary = client.get(f"{URL}/{created['id']}/summary").json
    assert (summary["customer_name"], summary["has_deposit"], summary["deposit_amount"]) == ("Ravi Kumar", False, 0)


def test_edit_not_found_and_duplicate(client, admin):
    assert client.put(f"{URL}/999", json={"name": "X", "has_deposit": False, "last_updated_by": admin["id"]}).status_code == 404
    client.post(URL, json={"name": "A", "phone": "111", "last_updated_by": admin["id"]})
    other = client.post(URL, json={"name": "B", "phone": "222", "last_updated_by": admin["id"]}).json
    res = client.put(f"{URL}/{other['id']}", json={"name": "B", "phone": "111", "has_deposit": False, "last_updated_by": admin["id"]})
    assert res.status_code == 409 and "(phone)" in res.json["error"]


def test_duplicate_phone(client, admin):
    client.post(URL, json={"name": "A", "phone": "999", "last_updated_by": admin["id"]})
    res = client.post(URL, json={"name": "B", "phone": "999", "last_updated_by": admin["id"]})
    assert res.status_code == 409 and "(phone)" in res.json["error"]


def test_delete_with_sales_is_blocked(client, admin):
    customer = client.post(URL, json={"name": "A", "last_updated_by": admin["id"]}).json
    item = client.post("/api/items", json={"item_name": "Tea", "purchase_price": 1, "selling_price": 2,
                                           "mrp": 2, "gst": 0, "stock": 5, "last_updated_by": admin["id"]}).json
    client.post("/api/sales", json={"customer_id": customer["id"], "created_by": admin["id"],
                                    "items": [{"item_id": item["id"], "quantity": 1}]})
    res = client.delete(f"{URL}/{customer['id']}")
    assert res.status_code == 409
    assert client.get(f"{URL}/{customer['id']}").status_code == 200


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"last_updated_by": 1}),
        ("post", URL, {"name": "A"}),
        ("post", URL, {"name": "A", "email": "not-an-email", "last_updated_by": 1}),
        ("post", URL, {"name": "A", "gstin": "BAD", "last_updated_by": 1}),
        ("post", URL, {"name": "A", "phone": 123, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "has_deposit": "yes", "last_updated_by": 1}),
        ("post", URL, {"name": "A", "has_deposit": True, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "has_deposit": True, "deposit_amount": 0, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "has_deposit": True, "deposit_amount": -10, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "has_deposit": True, "deposit_amount": "500", "last_updated_by": 1}),
        ("post", URL, {"name": "A", "has_deposit": False, "deposit_amount": 500, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "deposit_amount": 500, "last_updated_by": 1}),
        ("put", f"{URL}/1", {"name": "A", "last_updated_by": 1}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
