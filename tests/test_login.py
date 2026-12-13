import jwt
import pytest

from tests.conftest import TEST_SECRET_KEY

URL = "/api/users/login"
PASSWORD = "s3cret-pass"


@pytest.fixture
def cashier(client, db):
    cashier_role = next(r for r in client.get("/api/roles").json if r["name"] == "Cashier")
    return client.post(
        "/api/users",
        json={"username": "cashier1", "full_name": "Cashier One", "password": PASSWORD, "role_ids": [cashier_role["id"]]},
    ).json


def test_login_success(client, cashier):
    res = client.post(URL, json={"username": "cashier1", "password": PASSWORD})
    assert res.status_code == 200
    body = res.json
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 12 * 3600
    assert body["user"] == cashier

    claims = jwt.decode(body["access_token"], TEST_SECRET_KEY, algorithms=["HS256"])
    assert claims["sub"] == str(cashier["id"])
    assert claims["username"] == "cashier1"
    assert claims["roles"] == ["Cashier"]
    assert claims["exp"] - claims["iat"] == 12 * 3600


@pytest.mark.parametrize("username, password", [("cashier1", "wrong-password"), ("nobody", PASSWORD)])
def test_login_invalid_credentials(client, cashier, username, password):
    res = client.post(URL, json={"username": username, "password": password})
    assert res.status_code == 401
    assert res.json == {"error": "Invalid username or password"}


def test_login_user_without_password(client, cashier, test_schema):
    conn = test_schema()
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO users (username, full_name) VALUES ('legacy', 'Legacy')")
    conn.close()
    assert client.post(URL, json={"username": "legacy", "password": PASSWORD}).status_code == 401


def test_login_inactive_user(client, cashier):
    client.put(
        f"/api/users/{cashier['id']}", json={"username": "cashier1", "full_name": "Cashier One", "active": False}
    )
    res = client.post(URL, json={"username": "cashier1", "password": PASSWORD})
    assert res.status_code == 403
    assert client.post(URL, json={"username": "cashier1", "password": "wrong-password"}).status_code == 401


@pytest.mark.parametrize(
    "body", [None, {}, {"username": "x"}, {"password": "x"}, {"username": " ", "password": "x"}, {"username": "x", "password": 1}]
)
def test_login_validation(client, cursor, body):
    assert client.post(URL, json=body).status_code == 400
    cursor.execute.assert_not_called()


def test_missing_secret_key(monkeypatch):
    from app import create_app

    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app({"INIT_DB": False})
