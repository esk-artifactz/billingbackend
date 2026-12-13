from datetime import datetime, timedelta, timezone

import jwt
from flask import Blueprint, abort, current_app
from werkzeug.security import check_password_hash, generate_password_hash

from app.db import db_cursor
from app.utils import bool_field, id_list_field, json_body, serialize, string_field

users_bp = Blueprint("users", __name__)

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
JWT_ALGORITHM = "HS256"
_DUMMY_PASSWORD_HASH = generate_password_hash("timing-equalizer-not-a-real-password")

SELECT_USER = """
    SELECT u.id, u.username, u.full_name, u.active, u.last_updated,
           COALESCE(json_agg(json_build_object('id', r.id, 'name', r.name) ORDER BY r.id)
                    FILTER (WHERE r.id IS NOT NULL), '[]') AS roles
    FROM users u
    LEFT JOIN user_roles ur ON ur.user_id = u.id
    LEFT JOIN roles r ON r.id = ur.role_id
"""


def _password_hash(data, required):
    if "password" not in data and not required:
        return None
    password = data.get("password")
    if not isinstance(password, str) or not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        abort(400, f"'password' is required and must be {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} characters")
    return generate_password_hash(password)


def _validate(is_update):
    data = json_body()
    return (
        string_field(data, "username", 100),
        string_field(data, "full_name", 150),
        bool_field(data, "active", default=None if is_update else True),
        _password_hash(data, required=not is_update),
        id_list_field(data, "role_ids"),
    )


def _fetch_user(cur, user_id):
    cur.execute(f"{SELECT_USER} WHERE u.id = %s GROUP BY u.id", (user_id,))
    return cur.fetchone()


def _set_roles(cur, user_id, role_ids):
    if role_ids is None:
        return
    cur.execute("DELETE FROM user_roles WHERE user_id = %s", (user_id,))
    cur.execute(
        "INSERT INTO user_roles (user_id, role_id) SELECT %s, unnest(%s::bigint[])",
        (user_id, role_ids),
    )


@users_bp.post("/login")
def login():
    data = json_body()
    username, password = data.get("username"), data.get("password")
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        abort(400, "'username' and 'password' are required")
    with db_cursor() as cur:
        cur.execute("SELECT id, active, password_hash FROM users WHERE username = %s", (username.strip(),))
        creds = cur.fetchone()
        stored_hash = creds["password_hash"] if creds and creds["password_hash"] else None
        if not check_password_hash(stored_hash or _DUMMY_PASSWORD_HASH, password) or not stored_hash:
            abort(401, "Invalid username or password")
        if not creds["active"]:
            abort(403, "User account is inactive")
        user = _fetch_user(cur, creds["id"])

    expires_in = current_app.config["JWT_EXPIRES_HOURS"] * 3600
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user["id"]),
        "username": user["username"],
        "roles": [r["name"] for r in user["roles"]],
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    token = jwt.encode(claims, current_app.config["SECRET_KEY"], algorithm=JWT_ALGORITHM)
    return {"access_token": token, "token_type": "Bearer", "expires_in": expires_in, "user": serialize(user)}


@users_bp.get("")
def list_users():
    with db_cursor() as cur:
        cur.execute(f"{SELECT_USER} GROUP BY u.id ORDER BY u.id")
        return [serialize(r) for r in cur.fetchall()]


@users_bp.get("/<int:user_id>")
def get_user(user_id):
    with db_cursor() as cur:
        row = _fetch_user(cur, user_id)
    if not row:
        abort(404, "User not found")
    return serialize(row)


@users_bp.post("")
def create_user():
    username, full_name, active, password_hash, role_ids = _validate(is_update=False)
    with db_cursor() as cur:
        cur.execute(
            "INSERT INTO users (username, full_name, active, password_hash) VALUES (%s, %s, %s, %s) RETURNING id",
            (username, full_name, active, password_hash),
        )
        user_id = cur.fetchone()["id"]
        _set_roles(cur, user_id, role_ids)
        row = _fetch_user(cur, user_id)
    return serialize(row), 201


@users_bp.put("/<int:user_id>")
def update_user(user_id):
    username, full_name, active, password_hash, role_ids = _validate(is_update=True)
    with db_cursor() as cur:
        cur.execute(
            """UPDATE users SET username = %s, full_name = %s, active = %s,
                   password_hash = COALESCE(%s, password_hash), last_updated = CURRENT_TIMESTAMP
               WHERE id = %s RETURNING id""",
            (username, full_name, active, password_hash, user_id),
        )
        if not cur.fetchone():
            abort(404, "User not found")
        _set_roles(cur, user_id, role_ids)
        row = _fetch_user(cur, user_id)
    return serialize(row)
