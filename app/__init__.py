import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from flask import Flask, jsonify
from psycopg2.errors import ForeignKeyViolation, UniqueViolation
from werkzeug.exceptions import HTTPException

from .db import get_connection, init_db, release_connection
from .routes.configuration import configuration_bp
from .routes.customer_balances import customer_balances_bp
from .routes.customer_payments import customer_payments_bp
from .routes.customer_transactions import customer_transactions_bp
from .routes.customers import customers_bp
from .routes.employees import employees_bp
from .routes.expense_categories import expense_categories_bp
from .routes.expenses import expenses_bp
from .routes.items import items_bp
from .routes.purchases import purchases_bp
from .routes.reports import reports_bp
from .routes.roles import roles_bp
from .routes.sales import sales_bp
from .routes.sales_returns import sales_returns_bp
from .routes.suppliers import suppliers_bp
from .routes.users import users_bp

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(INIT_DB=True, SECRET_KEY=os.environ.get("SECRET_KEY"), JWT_EXPIRES_HOURS=12)
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"]:
        raise RuntimeError("SECRET_KEY environment variable is not set.")

    if app.config["INIT_DB"]:
        init_db()

    app.register_blueprint(configuration_bp, url_prefix="/api/configuration")
    app.register_blueprint(users_bp, url_prefix="/api/users")
    app.register_blueprint(roles_bp, url_prefix="/api/roles")
    app.register_blueprint(items_bp, url_prefix="/api/items")
    app.register_blueprint(suppliers_bp, url_prefix="/api/suppliers")
    app.register_blueprint(purchases_bp, url_prefix="/api/purchases")
    app.register_blueprint(customers_bp, url_prefix="/api/customers")
    app.register_blueprint(sales_bp, url_prefix="/api/sales")
    app.register_blueprint(customer_transactions_bp, url_prefix="/api/customer-transactions")
    app.register_blueprint(customer_balances_bp, url_prefix="/api/customer-balances")
    app.register_blueprint(customer_payments_bp, url_prefix="/api/customer-payments")
    app.register_blueprint(reports_bp, url_prefix="/api/reports")
    app.register_blueprint(sales_returns_bp, url_prefix="/api/sales-returns")
    app.register_blueprint(expenses_bp, url_prefix="/api/expenses")
    app.register_blueprint(expense_categories_bp, url_prefix="/api/expense-categories")
    app.register_blueprint(employees_bp, url_prefix="/api/employees")

    @app.get("/health")
    def health():
        try:
            conn = get_connection()
        except (psycopg2.Error, RuntimeError):
            app.logger.exception("Database health check failed")
            return {"status": "unhealthy", "db": "unavailable"}, 503
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        finally:
            release_connection(conn)
        return {"status": "healthy", "db": "connected"}

    @app.errorhandler(HTTPException)
    def handle_http_error(err):
        return jsonify(error=err.description), err.code

    @app.errorhandler(UniqueViolation)
    def handle_unique_violation(err):
        return jsonify(error=err.diag.message_detail or "Record already exists"), 409

    @app.errorhandler(ForeignKeyViolation)
    def handle_foreign_key_violation(err):
        return jsonify(error=err.diag.message_detail or "Referenced record does not exist"), 400

    return app
