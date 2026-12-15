import pytest

URL = "/api/purchases"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    supplier = client.post("/api/suppliers", json={"name": "Assam Tea Co", "last_updated_by": user["id"]}).json

    def item(name, gst):
        body = {"item_name": name, "purchase_price": 50, "selling_price": 90, "mrp": 100,
                "gst": gst, "stock": 10, "last_updated_by": user["id"]}
        return client.post("/api/items", json=body).json["id"]

    return {"user": user["id"], "supplier": supplier["id"], "tea": item("Green Tea", 5), "sugar": item("Sugar", 12)}


def _purchase(refs, lines, **overrides):
    body = {"supplier_id": refs["supplier"], "invoice_number": "INV-1", "purchase_date": "2026-12-01",
            "items": lines, "last_updated_by": refs["user"]}
    return {**body, **overrides}


def _item(client, item_id):
    return client.get(f"/api/items/{item_id}").json


def test_create_and_get(client, refs):
    lines = [{"item_id": refs["tea"], "quantity": 5.5, "unit_price": 60},
             {"item_id": refs["sugar"], "quantity": 2, "unit_price": 40.25, "gst": 18}]
    res = client.post(URL, json=_purchase(refs, lines))
    assert res.status_code == 201
    created = res.json
    assert created["supplier_name"] == "Assam Tea Co"
    assert created["purchase_date"] == "2026-12-01"
    assert [(i["item_name"], i["quantity"], i["unit_price"], i["gst"], i["amount"]) for i in created["items"]] == [
        ("Green Tea", 5.5, 60, 5, 330), ("Sugar", 2, 40.25, 18, 80.5)
    ]
    assert (created["subtotal"], created["gst_amount"], created["total_amount"]) == (410.5, 30.99, 441.49)

    tea, sugar = _item(client, refs["tea"]), _item(client, refs["sugar"])
    assert (tea["stock"], tea["purchase_price"]) == (15.5, 60)
    assert (sugar["stock"], sugar["purchase_price"]) == (12, 40.25)

    assert client.get(f"{URL}?from_date=2026-12-01&to_date=2026-12-01").json == [created]
    assert client.get(f"{URL}/{created['id']}").json == created


def test_list_by_date_range(client, refs):
    line = [{"item_id": refs["tea"], "quantity": 1, "unit_price": 1}]
    ids = {d: client.post(URL, json=_purchase(refs, line, invoice_number=f"INV-{d}", purchase_date=d)).json["id"]
           for d in ("2026-11-30", "2026-12-01", "2026-12-05")}

    def listed(query):
        return [p["id"] for p in client.get(f"{URL}?{query}").json]

    assert listed("from_date=2026-12-01&to_date=2026-12-05") == [ids["2026-12-01"], ids["2026-12-05"]]
    assert listed("from_date=2026-11-01&to_date=2026-11-30") == [ids["2026-11-30"]]
    assert listed("to_date=2026-12-01") == [ids["2026-12-01"]]
    assert listed("from_date=2026-12-02&to_date=2026-12-04") == []
    assert listed("") == []


@pytest.mark.parametrize("query", ["from_date=2026-12-05&to_date=2026-12-01", "from_date=01-12-2026", "to_date=2026-02-30"])
def test_invalid_date_range(client, cursor, query):
    assert client.get(f"{URL}?{query}").status_code == 400
    cursor.execute.assert_not_called()


def test_update_adjusts_stock(client, refs):
    created = client.post(URL, json=_purchase(refs, [{"item_id": refs["tea"], "quantity": 5, "unit_price": 60}])).json

    lines = [{"item_id": refs["tea"], "quantity": 2, "unit_price": 55}, {"item_id": refs["sugar"], "quantity": 3, "unit_price": 30}]
    res = client.put(f"{URL}/{created['id']}", json=_purchase(refs, lines, invoice_number="INV-1A"))
    assert res.status_code == 200
    assert res.json["invoice_number"] == "INV-1A"
    assert [i["item_id"] for i in res.json["items"]] == [refs["tea"], refs["sugar"]]
    assert res.json["last_updated"] > created["last_updated"]

    assert (_item(client, refs["tea"])["stock"], _item(client, refs["tea"])["purchase_price"]) == (12, 55)
    assert _item(client, refs["sugar"])["stock"] == 13


def test_update_rejects_negative_stock(client, refs):
    created = client.post(URL, json=_purchase(refs, [{"item_id": refs["tea"], "quantity": 5, "unit_price": 60}])).json
    tea = _item(client, refs["tea"])
    client.put(f"/api/items/{refs['tea']}", json={**tea, "stock": 1})

    res = client.put(f"{URL}/{created['id']}", json=_purchase(refs, [{"item_id": refs["sugar"], "quantity": 1, "unit_price": 30}]))
    assert res.status_code == 409
    assert "Green Tea" in res.json["error"]
    assert client.get(f"{URL}/{created['id']}").json == created
    assert _item(client, refs["tea"])["stock"] == 1


def test_unknown_references(client, refs):
    res = client.post(URL, json=_purchase(refs, [{"item_id": 999, "quantity": 1, "unit_price": 1}]))
    assert res.status_code == 400 and "999" in res.json["error"]
    assert client.get(f"{URL}?from_date=2026-12-01&to_date=2026-12-01").json == []

    res = client.post(URL, json=_purchase(refs, [{"item_id": refs["tea"], "quantity": 1, "unit_price": 1}], supplier_id=999))
    assert res.status_code == 400 and "suppliers" in res.json["error"]


def test_duplicate_invoice_and_not_found(client, refs):
    body = _purchase(refs, [{"item_id": refs["tea"], "quantity": 1, "unit_price": 1}])
    client.post(URL, json=body)
    res = client.post(URL, json=body)
    assert res.status_code == 409 and "invoice_number" in res.json["error"]
    assert _item(client, refs["tea"])["stock"] == 11

    assert client.get(f"{URL}/999").status_code == 404
    assert client.put(f"{URL}/999", json=body).status_code == 404


LINE = {"item_id": 1, "quantity": 1, "unit_price": 1}
VALID = {"supplier_id": 1, "invoice_number": "A", "purchase_date": "2026-12-01", "items": [LINE], "last_updated_by": 1}


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {**VALID, "supplier_id": None}),
        ("post", URL, {**VALID, "invoice_number": " "}),
        ("post", URL, {**VALID, "purchase_date": "01-12-2026"}),
        ("post", URL, {**VALID, "purchase_date": "2026-02-30"}),
        ("post", URL, {**VALID, "items": []}),
        ("post", URL, {**VALID, "items": [1]}),
        ("post", URL, {**VALID, "items": [{**LINE, "quantity": 0}]}),
        ("post", URL, {**VALID, "items": [{**LINE, "unit_price": -1}]}),
        ("post", URL, {**VALID, "items": [{**LINE, "gst": 101}]}),
        ("post", URL, {**VALID, "items": [{"quantity": 1, "unit_price": 1}]}),
        ("post", URL, {**VALID, "items": [LINE, LINE]}),
        ("put", f"{URL}/1", {**VALID, "last_updated_by": "x"}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400
    assert "error" in res.json
    cursor.execute.assert_not_called()
