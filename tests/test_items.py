import pytest

URL = "/api/items"


@pytest.fixture
def refs(client, db):
    return client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json["id"]


def _item(refs, **overrides):
    body = {
        "item_name": " Green Tea ",
        "purchase_price": 80,
        "selling_price": 99.5,
        "mrp": 120,
        "gst": 5,
        "last_updated_by": refs,
    }
    return {**body, **overrides}


def test_crud(client, refs):
    res = client.post(URL, json=_item(refs))
    assert res.status_code == 201
    created = res.json
    assert created["item_name"] == "Green Tea"
    assert "unit_id" not in created and "unit" not in created
    assert (created["purchase_price"], created["selling_price"], created["mrp"], created["gst"]) == (80, 99.5, 120, 5)
    assert created["stock"] == 0
    assert created["active"] is True
    assert created["last_updated_by_username"] == "admin"

    assert client.get(URL).json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created

    body = _item(refs, item_name="Green Tea 250g", selling_price=110.25, stock=12.5, active=False)
    res = client.put(f"{URL}/{created['id']}", json=body)
    assert res.status_code == 200
    assert res.json["item_name"] == "Green Tea 250g"
    assert res.json["selling_price"] == 110.25 and res.json["stock"] == 12.5
    assert res.json["active"] is False
    assert res.json["last_updated"] > created["last_updated"]
    assert res.json["last_updated"].endswith("+05:30")


def test_not_found(client, refs):
    assert client.get(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json=_item(refs, stock=0, active=True)).status_code == 404


def test_duplicate_name(client, refs):
    client.post(URL, json=_item(refs))
    res = client.post(URL, json=_item(refs))
    assert res.status_code == 409
    assert "(item_name)" in res.json["error"]


def test_unknown_user(client, refs):
    res = client.post(URL, json=_item(refs, last_updated_by=999))
    assert res.status_code == 400
    assert "users" in res.json["error"]


VALID = {"item_name": "A", "purchase_price": 1, "selling_price": 1, "mrp": 1, "gst": 0, "last_updated_by": 1}


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {**VALID, "item_name": " "}),
        ("post", URL, {**VALID, "item_name": "x" * 151}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "purchase_price"}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "mrp"}),
        ("post", URL, {**VALID, "purchase_price": "10"}),
        ("post", URL, {**VALID, "purchase_price": True}),
        ("post", URL, {**VALID, "purchase_price": -1}),
        ("post", URL, {**VALID, "selling_price": 1.005}),
        ("post", URL, {**VALID, "selling_price": 2, "mrp": 1}),
        ("post", URL, {**VALID, "gst": 100.01}),
        ("post", URL, {**VALID, "stock": 1.0005}),
        ("post", URL, {**VALID, "mrp": 1e11}),
        ("post", URL, {**VALID, "active": "yes"}),
        ("put", f"{URL}/1", {**VALID, "active": True}),
        ("put", f"{URL}/1", {**VALID, "stock": 1}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
