import pytest

URL = "/api/employees"


@pytest.fixture
def user(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json["id"]


def test_create_get_update_soft_delete(client, user):
    res = client.post(URL, json={"name": " Murugan ", "phone": "9876543210", "designation": "Driver", "last_updated_by": user})
    assert res.status_code == 201
    created = res.json
    assert (created["name"], created["phone"], created["designation"], created["active"]) == ("Murugan", "9876543210", "Driver", True)
    assert created["last_updated_by_username"] == "admin" and created["last_updated"].endswith("+05:30")
    assert client.get(URL).json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created

    res = client.put(f"{URL}/{created['id']}", json={"name": "Murugan K", "designation": "Delivery", "active": True, "last_updated_by": user})
    assert res.status_code == 200
    assert (res.json["name"], res.json["phone"], res.json["designation"]) == ("Murugan K", None, "Delivery")

    assert client.delete(f"{URL}/{created['id']}").status_code == 204
    assert client.get(f"{URL}/{created['id']}").json["active"] is False
    assert client.get(URL).json == []
    assert [e["id"] for e in client.get(f"{URL}?include_inactive=true").json] == [created["id"]]

    res = client.put(f"{URL}/{created['id']}", json={"name": "Murugan K", "active": True, "last_updated_by": user})
    assert res.json["active"] is True


def test_not_found_and_duplicate_phone(client, user):
    assert client.get(f"{URL}/999").status_code == 404
    assert client.delete(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json={"name": "X", "active": True, "last_updated_by": user}).status_code == 404
    client.post(URL, json={"name": "A", "phone": "111", "last_updated_by": user})
    res = client.post(URL, json={"name": "B", "phone": "111", "last_updated_by": user})
    assert res.status_code == 409 and "(phone)" in res.json["error"]


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {"last_updated_by": 1}),
        ("post", URL, {"name": " ", "last_updated_by": 1}),
        ("post", URL, {"name": "A", "phone": 123, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "designation": "x" * 101, "last_updated_by": 1}),
        ("post", URL, {"name": "A", "active": "yes", "last_updated_by": 1}),
        ("post", URL, {"name": "A"}),
        ("put", f"{URL}/1", {"name": "A", "last_updated_by": 1}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400 and "error" in res.json
    cursor.execute.assert_not_called()
