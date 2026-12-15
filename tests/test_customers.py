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

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created

    assert client.delete(f"{URL}/{created['id']}").status_code == 204
    assert client.get(f"{URL}/{created['id']}").status_code == 404
    assert client.delete(f"{URL}/{created['id']}").status_code == 404


def test_duplicate_phone(client, admin):
    client.post(URL, json={"name": "A", "phone": "999", "last_updated_by": admin["id"]})
    res = client.post(URL, json={"name": "B", "phone": "999", "last_updated_by": admin["id"]})
    assert res.status_code == 409 and "(phone)" in res.json["error"]


def test_delete_with_sales_is_blocked(client, admin):
    customer = client.post(URL, json={"name": "A", "last_updated_by": admin["id"]}).json
    unit = client.post("/api/configuration", json={"unit_name": "Piece", "unit": "pc", "last_updated_by": admin["id"]}).json
    item = client.post("/api/items", json={"item_name": "Tea", "unit_id": unit["id"], "purchase_price": 1, "selling_price": 2,
                                           "mrp": 2, "gst": 0, "stock": 5, "last_updated_by": admin["id"]}).json
    client.post("/api/sales", json={"customer_id": customer["id"], "created_by": admin["id"],
                                    "items": [{"item_id": item["id"], "quantity": 1}]})
    res = client.delete(f"{URL}/{customer['id']}")
    assert res.status_code == 409
    assert client.get(f"{URL}/{customer['id']}").status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        None,
        {"last_updated_by": 1},
        {"name": "A"},
        {"name": "A", "email": "not-an-email", "last_updated_by": 1},
        {"name": "A", "gstin": "BAD", "last_updated_by": 1},
        {"name": "A", "phone": 123, "last_updated_by": 1},
    ],
)
def test_validation(client, cursor, body):
    res = client.post(URL, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
