import pytest

URL = "/api/expenses"


@pytest.fixture
def refs(client, db):
    user = client.post("/api/users", json={"username": "admin", "full_name": "Admin", "password": "s3cret-pass"}).json["id"]

    def employee(name):
        return client.post("/api/employees", json={"name": name, "last_updated_by": user}).json["id"]

    categories = {c["name"]: c["id"] for c in client.get("/api/expense-categories").json}
    return {"user": user, "murugan": employee("Murugan"), "selvi": employee("Selvi"), "categories": categories}


def _expense(refs, **overrides):
    return {"expense_date": "2026-12-10", "category_id": refs["categories"]["Fuel"], "employee_id": refs["murugan"],
            "amount": 1500, "last_updated_by": refs["user"], **overrides}


def test_create_get_update_delete(client, refs):
    res = client.post(URL, json=_expense(refs, description=" Diesel for TN-01 "))
    assert res.status_code == 201
    created = res.json
    assert (created["expense_date"], created["category"], created["amount"], created["payment_mode"]) == ("2026-12-10", "Fuel", 1500, "Cash")
    assert (created["category_id"], created["employee_id"], created["employee_name"]) == (
        refs["categories"]["Fuel"], refs["murugan"], "Murugan")
    assert created["description"] == "Diesel for TN-01" and created["last_updated_by_username"] == "admin"
    assert created["last_updated"].endswith("+05:30")
    assert client.get(f"{URL}/{created['id']}").json == created

    body = _expense(refs, category_id=refs["categories"]["Vehicle FC"], employee_id=refs["selvi"], amount=2500.5, payment_mode="UPI")
    res = client.put(f"{URL}/{created['id']}", json=body)
    assert res.status_code == 200
    updated = res.json
    assert (updated["category"], updated["employee_name"], updated["amount"], updated["payment_mode"], updated["description"]) == (
        "Vehicle FC", "Selvi", 2500.5, "UPI", None)
    assert updated["last_updated"] > created["last_updated"]

    assert client.delete(f"{URL}/{created['id']}").status_code == 204
    assert client.get(f"{URL}/{created['id']}").status_code == 404
    assert client.delete(f"{URL}/{created['id']}").status_code == 404
    assert client.put(f"{URL}/{created['id']}", json=_expense(refs)).status_code == 404


def test_category_by_name(client, refs):
    res = client.post(URL, json={**_expense(refs, category=" tea/coffee "), "category_id": None})
    assert res.status_code == 201 and res.json["category"] == "Tea/Coffee"
    res = client.post(URL, json={**_expense(refs, category="Unknown"), "category_id": None})
    assert res.status_code == 400 and "category" in res.json["error"]


def test_list_by_date_range_with_totals(client, refs):
    fuel, tea = refs["categories"]["Fuel"], refs["categories"]["Tea/Coffee"]
    client.post(URL, json=_expense(refs, expense_date="2026-12-01", category_id=tea, employee_id=refs["selvi"], amount=120))
    client.post(URL, json=_expense(refs, expense_date="2026-12-05", amount=1500))
    client.post(URL, json=_expense(refs, expense_date="2026-12-06", amount=800.25))
    client.post(URL, json=_expense(refs, expense_date="2026-11-30", amount=999))

    result = client.get(f"{URL}?from_date=2026-12-01&to_date=2026-12-31").json
    assert (result["from_date"], result["to_date"], result["count"], result["total_amount"]) == ("2026-12-01", "2026-12-31", 3, 2420.25)
    assert result["by_category"] == [{"category_id": fuel, "category": "Fuel", "count": 2, "total_amount": 2300.25},
                                     {"category_id": tea, "category": "Tea/Coffee", "count": 1, "total_amount": 120}]
    assert result["by_employee"] == [{"employee_id": refs["murugan"], "employee_name": "Murugan", "count": 2, "total_amount": 2300.25},
                                     {"employee_id": refs["selvi"], "employee_name": "Selvi", "count": 1, "total_amount": 120}]
    assert [e["expense_date"] for e in result["expenses"]] == ["2026-12-01", "2026-12-05", "2026-12-06"]

    empty = client.get(f"{URL}?from_date=2026-12-02&to_date=2026-12-04").json
    assert (empty["count"], empty["total_amount"], empty["by_category"], empty["by_employee"], empty["expenses"]) == (0, 0, [], [], [])


def test_defaults_to_today(client, refs):
    created = client.post(URL, json={k: v for k, v in _expense(refs).items() if k != "expense_date"}).json
    assert created["expense_date"] == created["last_updated"][:10]
    assert [e["id"] for e in client.get(URL).json["expenses"]] == [created["id"]]


def test_inactive_employee_and_category(client, refs):
    created = client.post(URL, json=_expense(refs)).json
    assert client.delete(f"/api/employees/{refs['murugan']}").status_code == 204
    assert client.delete(f"/api/expense-categories/{refs['categories']['Fuel']}").status_code == 204

    res = client.post(URL, json=_expense(refs, category_id=refs["categories"]["Rent"]))
    assert res.status_code == 400 and "Employee" in res.json["error"]
    res = client.post(URL, json=_expense(refs, employee_id=refs["selvi"]))
    assert res.status_code == 400 and "category" in res.json["error"]

    res = client.put(f"{URL}/{created['id']}", json=_expense(refs, amount=1600))
    assert res.status_code == 200 and (res.json["amount"], res.json["employee_name"], res.json["category"]) == (1600, "Murugan", "Fuel")


def test_category_names_endpoint(client, refs):
    client.post("/api/expense-categories", json={"name": "Toll", "last_updated_by": refs["user"]})
    client.delete(f"/api/expense-categories/{refs['categories']['Rent']}")
    names = client.get(f"{URL}/categories").json
    assert "Toll" in names and "Fuel" in names and "Rent" not in names
    assert names == sorted(names, key=str.lower)


def test_unknown_references(client, refs):
    assert client.post(URL, json=_expense(refs, last_updated_by=999)).status_code == 400
    res = client.post(URL, json=_expense(refs, employee_id=999))
    assert res.status_code == 400 and "Employee" in res.json["error"]
    res = client.post(URL, json=_expense(refs, category_id=999))
    assert res.status_code == 400 and "category" in res.json["error"]


VALID = {"category_id": 1, "employee_id": 1, "amount": 100, "last_updated_by": 1}


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", URL, None),
        ("post", URL, {k: v for k, v in VALID.items() if k != "category_id"}),
        ("post", URL, {**VALID, "category_id": None, "category": "  "}),
        ("post", URL, {**VALID, "category_id": "Fuel"}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "employee_id"}),
        ("post", URL, {**VALID, "employee_id": "Murugan"}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "amount"}),
        ("post", URL, {**VALID, "amount": 0}),
        ("post", URL, {**VALID, "amount": -5}),
        ("post", URL, {**VALID, "amount": "100"}),
        ("post", URL, {**VALID, "amount": 1.001}),
        ("post", URL, {**VALID, "payment_mode": "Credit"}),
        ("post", URL, {**VALID, "expense_date": "10-12-2026"}),
        ("post", URL, {**VALID, "description": 5}),
        ("post", URL, {k: v for k, v in VALID.items() if k != "last_updated_by"}),
        ("put", f"{URL}/1", {**VALID, "amount": 0}),
    ],
)
def test_validation(client, cursor, method, path, body):
    res = getattr(client, method)(path, json=body)
    assert res.status_code == 400 and "error" in res.json
    cursor.execute.assert_not_called()


def test_invalid_range(client, cursor):
    assert client.get(f"{URL}?from_date=2026-12-05&to_date=2026-12-01").status_code == 400
    cursor.execute.assert_not_called()


def test_migrates_text_categories(test_schema, monkeypatch):
    from app.db import init_db

    monkeypatch.setattr("app.db.get_connection", test_schema)
    init_db()
    conn = test_schema()
    with conn, conn.cursor() as cur:
        cur.execute("DROP TABLE expenses")
        cur.execute("INSERT INTO users (username, full_name) VALUES ('admin', 'Admin') RETURNING id")
        user_id = cur.fetchone()[0]
        cur.execute("""
            CREATE TABLE expenses (
                id BIGINT PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
                expense_date DATE NOT NULL, category VARCHAR(50) NOT NULL, amount NUMERIC(14,2) NOT NULL,
                payment_mode VARCHAR(20) NOT NULL, description VARCHAR(300),
                last_updated TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_updated_by BIGINT NOT NULL REFERENCES users(id)
            )
        """)
        cur.execute(
            """INSERT INTO expenses (expense_date, category, amount, payment_mode, last_updated_by) VALUES
                   ('2026-12-01', 'fuel', 10, 'Cash', %(u)s), ('2026-12-01', 'Toll', 20, 'Cash', %(u)s),
                   ('2026-12-02', 'TOLL', 30, 'Cash', %(u)s)""",
            {"u": user_id},
        )
    init_db()
    init_db()
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT e.amount, lower(c.name), e.employee_id FROM expenses e
                       JOIN expense_categories c ON c.id = e.category_id ORDER BY e.id""")
        assert cur.fetchall() == [(10, "fuel", None), (20, "toll", None), (30, "toll", None)]
        cur.execute("SELECT count(*) FROM expense_categories WHERE lower(name) IN ('fuel', 'toll')")
        assert cur.fetchone() == (2,)
        cur.execute("TRUNCATE expenses, expense_categories, users RESTART IDENTITY CASCADE")
    conn.close()
