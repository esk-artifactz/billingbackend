import pytest

URL = "/api/suppliers"
GSTIN = "29ABCDE1234F1Z5"


@pytest.fixture
def admin(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json


def test_crud(client, admin):
    body = {"name": " Assam Tea Co ", "phone": " 9876543210 ", "gstin": GSTIN.lower(), "last_updated_by": admin["id"]}
    res = client.post(URL, json=body)
    assert res.status_code == 201
    created = res.json
    assert created["name"] == "Assam Tea Co" and created["phone"] == "9876543210"
    assert created["gstin"] == GSTIN and created["address"] is None
    assert created["active"] is True and created["last_updated_by_username"] == "admin"

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created

    body = {"name": "Assam Tea", "address": "Guwahati", "gstin": "", "active": False, "last_updated_by": admin["id"]}
    res = client.put(f"{URL}/{created['id']}", json=body)
    assert res.status_code == 200
    assert res.json["name"] == "Assam Tea" and res.json["address"] == "Guwahati"
    assert res.json["phone"] is None and res.json["gstin"] is None
    assert res.json["active"] is False


def test_not_found(client, admin):
    assert client.get(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json={"name": "X", "active": True, "last_updated_by": admin["id"]}).status_code == 404


@pytest.mark.parametrize("second, field", [({"name": "A"}, "name"), ({"name": "B", "gstin": GSTIN}, "gstin")])
def test_duplicates(client, admin, second, field):
    client.post(URL, json={"name": "A", "gstin": GSTIN, "last_updated_by": admin["id"]})
    res = client.post(URL, json={**second, "last_updated_by": admin["id"]})
    assert res.status_code == 409
    assert f"({field})" in res.json["error"]


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"last_updated_by": 1}),
        ("post", URL, {"name": "A", "gstin": "INVALID", "last_updated_by": 1}),
        ("post", URL, {"name": "A", "phone": 12345, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "phone": "1" * 21, "last_updated_by": 1}),
        ("post", URL, {"name": "A"}),
        ("put", f"{URL}/1", {"name": "A", "last_updated_by": 1}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
