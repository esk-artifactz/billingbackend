import uuid
from contextlib import contextmanager
from unittest.mock import MagicMock

import psycopg2
import pytest

from app import create_app
from app.db import _get_database_url, init_db

TEST_SECRET_KEY = "test-secret-key-at-least-32-bytes-long"


@pytest.fixture
def app():
    return create_app({"TESTING": True, "INIT_DB": False, "SECRET_KEY": TEST_SECRET_KEY})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def cursor(monkeypatch):
    cur = MagicMock()

    @contextmanager
    def fake_db_cursor():
        yield cur

    for module in ("configuration", "users", "roles", "items", "suppliers", "purchases", "customers", "sales", "customer_transactions", "customer_balances", "customer_payments", "reports", "sales_returns", "expenses", "employees", "expense_categories"):
        monkeypatch.setattr(f"app.routes.{module}.db_cursor", fake_db_cursor)
    return cur


@pytest.fixture(scope="module")
def test_schema():
    url = _get_database_url().replace("-pooler", "")
    schema = f"test_{uuid.uuid4().hex[:10]}"
    try:
        admin = psycopg2.connect(url, connect_timeout=15)
    except psycopg2.OperationalError as err:
        pytest.skip(f"Database unreachable: {err}")
    admin.autocommit = True
    admin.cursor().execute(f'CREATE SCHEMA "{schema}"')

    def connect():
        return psycopg2.connect(url, connect_timeout=15, options=f"-c search_path={schema}")

    try:
        yield connect
    finally:
        admin.cursor().execute(f'DROP SCHEMA "{schema}" CASCADE')
        admin.close()


@pytest.fixture
def db(test_schema, monkeypatch):
    monkeypatch.setattr("app.db.get_connection", test_schema)
    init_db()
    yield
    conn = test_schema()
    with conn, conn.cursor() as cur:
        cur.execute("TRUNCATE sale_invoice_sequences, expenses, expense_categories, employees, customer_payments, sales_return_items, sales_returns, customer_balances, customer_transactions, sale_items, sales, customers, purchase_items, purchases, suppliers, items, user_roles, configuration, roles, users RESTART IDENTITY CASCADE")
    conn.close()
