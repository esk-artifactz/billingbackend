import pytest

URL = "/api/configuration"


@pytest.fixture
def admin(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json


def test_crud(client, admin):
    res = client.post(URL, json={"unit_name": " Kg ", "last_updated_by": admin["id"]})
    assert res.status_code == 201
    created = res.json
    assert created["unit_name"] == "Kg"
    assert created["active"] is True
    assert created["last_updated_by"] == admin["id"]
    assert created["last_updated_by_username"] == "admin"

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created

    res = client.put(f"{URL}/{created['id']}", json={"unit_name": "Kg", "active": False, "last_updated_by": admin["id"]})
    assert res.status_code == 200
    assert res.json["active"] is False
    assert res.json["last_updated"] > created["last_updated"]


def test_not_found(client, admin):
    assert client.get(f"{URL}/999").status_code == 404
    body = {"unit_name": "X", "active": True, "last_updated_by": admin["id"]}
    assert client.put(f"{URL}/999", json=body).status_code == 404


def test_duplicate_unit_name(client, admin):
    body = {"unit_name": "Kg", "last_updated_by": admin["id"]}
    client.post(URL, json=body)
    res = client.post(URL, json=body)
    assert res.status_code == 409
    assert "unit_name" in res.json["error"]


def test_unknown_user(client, admin):
    res = client.post(URL, json={"unit_name": "Kg", "last_updated_by": 999})
    assert res.status_code == 400
    assert "users" in res.json["error"]


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"last_updated_by": 1}),
        ("post", URL, {"unit_name": "  ", "last_updated_by": 1}),
        ("post", URL, {"unit_name": "A"}),
        ("post", URL, {"unit_name": "A", "last_updated_by": "admin"}),
        ("post", URL, {"unit_name": "A", "last_updated_by": 1, "active": "yes"}),
        ("put", f"{URL}/1", {"unit_name": "A", "last_updated_by": 1}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
