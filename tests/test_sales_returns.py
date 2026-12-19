import pytest

URL = "/api/sales-returns"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json
    customer = client.post("/api/customers", json={"name": "Ravi", "last_updated_by": user["id"]}).json

    def item(name, gst):
        body = {"item_name": name, "purchase_price": 50, "selling_price": 90, "mrp": 100, "gst": gst, "stock": 10,
                "last_updated_by": user["id"]}
        return client.post("/api/items", json=body).json["id"]

    return {"user": user["id"], "customer": customer["id"], "tea": item("Green Tea", 5), "sugar": item("Sugar", 12)}


def _sell(client, refs, lines, payment_mode="UPI", customer=True):
    body = {"created_by": refs["user"], "payment_mode": payment_mode,
            "items": [{"item_id": refs[name], "quantity": qty} for name, qty in lines],
            **({"customer_id": refs["customer"]} if customer else {})}
    return client.post("/api/sales", json=body).json


def _return(client, refs, sale, lines, refund_mode, **extra):
    body = {"sale_id": sale["id"], "refund_mode": refund_mode, "created_by": refs["user"],
            "items": [{"item_id": refs[name], "quantity": qty} for name, qty in lines], **extra}
    return client.post(URL, json=body)


def _stock(client, refs, name):
    return client.get(f"/api/items/{refs[name]}").json["stock"]


def _customer(client, refs):
    boxes = {t["item_name"]: t["full_box_count"] for t in client.get("/api/customer-transactions").json}
    balance = client.get("/api/customer-balances").json[0]
    payments = [(p["payment_mode"], p["amount"], p["sales_return_id"] is not None)
                for p in client.get(f"/api/customer-payments?customer_id={refs['customer']}").json]
    return boxes, (balance["total_amount"], balance["paid_amount"], balance["balance_amount"]), payments


def test_cash_refund_then_adjust(client, refs):
    sale = _sell(client, refs, [("tea", 4), ("sugar", 2)])
    assert sale["total_amount"] == 579.6

    res = _return(client, refs, sale, [("tea", 1)], "Cash", reason=" Damaged cylinder ")
    assert res.status_code == 201
    ret = res.json
    assert (ret["sale_id"], ret["customer_name"], ret["refund_mode"], ret["reason"]) == (sale["id"], "Ravi", "Cash", "Damaged cylinder")
    assert [(i["item_name"], i["quantity"], i["unit_price"], i["gst"], i["amount"]) for i in ret["items"]] == [("Green Tea", 1, 90, 5, 90)]
    assert (ret["subtotal"], ret["gst_amount"], ret["total_amount"]) == (90, 4.5, 94.5)
    assert ret["return_time"].endswith("+05:30")
    assert _stock(client, refs, "tea") == 7
    assert _customer(client, refs) == (
        {"Green Tea": 3, "Sugar": 2}, (485.1, 485.1, 0), [("Cash", -94.5, True), ("UPI", 579.6, False)],
    )

    res = _return(client, refs, sale, [("tea", 3), ("sugar", 2)], "Adjust")
    assert res.status_code == 201 and res.json["total_amount"] == 485.1
    assert (_stock(client, refs, "tea"), _stock(client, refs, "sugar")) == (10, 10)
    assert _customer(client, refs) == (
        {"Green Tea": 0, "Sugar": 0}, (0, 485.1, -485.1), [("Cash", -94.5, True), ("UPI", 579.6, False)],
    )

    res = _return(client, refs, sale, [("tea", 0.5)], "Cash")
    assert res.status_code == 400 and "left to return" in res.json["error"]
    assert client.delete(f"/api/sales/{sale['id']}").status_code == 409

    summary = client.get(f"/api/customers/{refs['customer']}/summary").json
    assert summary["payments_by_mode"]["Cash"] == -94.5 and summary["pending_amount"] == -485.1


def test_walk_in_return(client, refs):
    sale = _sell(client, refs, [("tea", 2)], payment_mode="Cash", customer=False)
    res = _return(client, refs, sale, [("tea", 2)], "Adjust")
    assert res.status_code == 400 and "customer" in res.json["error"]

    res = _return(client, refs, sale, [("tea", 2)], "Cash")
    assert res.status_code == 201 and res.json["customer_id"] is None and res.json["total_amount"] == 189
    assert _stock(client, refs, "tea") == 10
    assert client.get("/api/customer-payments").json == []


def test_unknown_sale_and_item(client, refs):
    sale = _sell(client, refs, [("tea", 1)])
    assert _return(client, refs, {"id": 999}, [("tea", 1)], "Cash").status_code == 404
    res = _return(client, refs, sale, [("sugar", 1)], "Cash")
    assert res.status_code == 400 and "not part of sale" in res.json["error"]
    assert _stock(client, refs, "sugar") == 10


VALID = {"sale_id": 1, "refund_mode": "Cash", "created_by": 1, "items": [{"item_id": 1, "quantity": 1}]}


@pytest.mark.parametrize(
    "body",
    [
        None,
        {k: v for k, v in VALID.items() if k != "sale_id"},
        {k: v for k, v in VALID.items() if k != "refund_mode"},
        {k: v for k, v in VALID.items() if k != "created_by"},
        {**VALID, "refund_mode": "Credit"},
        {**VALID, "items": []},
        {**VALID, "items": [{"item_id": 1, "quantity": 0}]},
        {**VALID, "items": [{"item_id": 1, "quantity": 1}, {"item_id": 1, "quantity": 2}]},
        {**VALID, "reason": 5},
    ],
)
def test_validation(client, cursor, body):
    res = client.post(URL, json=body)
    assert res.status_code == 400 and "error" in res.json
    cursor.execute.assert_not_called()
