import pytest

from app.db import DEFAULT_EXPENSE_CATEGORIES

URL = "/api/expense-categories"


@pytest.fixture
def user(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json["id"]


def test_defaults_are_seeded(client, user):
    names = [c["name"] for c in client.get(URL).json]
    assert sorted(names, key=str.lower) == names
    assert set(names) == set(DEFAULT_EXPENSE_CATEGORIES)


def test_create_soft_delete_and_reactivate(client, user):
    res = client.post(URL, json={"name": " Toll ", "last_updated_by": user})
    assert res.status_code == 201
    toll = res.json
    assert (toll["name"], toll["active"], toll["last_updated_by"]) == ("Toll", True, user)
    assert "Toll" in [c["name"] for c in client.get(URL).json]

    res = client.post(URL, json={"name": "TOLL", "last_updated_by": user})
    assert res.status_code == 409

    assert client.delete(f"{URL}/{toll['id']}").status_code == 204
    assert "Toll" not in [c["name"] for c in client.get(URL).json]
    inactive = [c for c in client.get(f"{URL}?include_inactive=true").json if c["id"] == toll["id"]]
    assert inactive[0]["active"] is False

    res = client.post(URL, json={"name": "toll", "last_updated_by": user})
    assert res.status_code == 201 and (res.json["id"], res.json["name"], res.json["active"]) == (toll["id"], "toll", True)

    assert client.delete(f"{URL}/999").status_code == 404


@pytest.mark.parametrize("body", [None, {"last_updated_by": 1}, {"name": " ", "last_updated_by": 1},
                                  {"name": "x" * 51, "last_updated_by": 1}, {"name": "Toll"}])
def test_validation(client, cursor, body):
    res = client.post(URL, json=body)
    assert res.status_code == 400 and "error" in res.json
    cursor.execute.assert_not_called()
