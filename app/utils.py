from datetime import datetime

from flask import abort, request


def serialize(row):
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Request body must be a JSON object")
    return data


def string_field(data, field, max_len):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        abort(400, f"'{field}' is required and must be a non-empty string")
    value = value.strip()
    if len(value) > max_len:
        abort(400, f"'{field}' must be at most {max_len} characters")
    return value


def bool_field(data, field, default=None):
    if field not in data and default is not None:
        return default
    if not isinstance(data.get(field), bool):
        abort(400, f"'{field}' is required and must be a boolean")
    return data[field]


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def id_field(data, field):
    if not _is_id(data.get(field)):
        abort(400, f"'{field}' is required and must be a positive integer")
    return data[field]


def id_list_field(data, field):
    if field not in data:
        return None
    values = data[field]
    if not isinstance(values, list) or not all(_is_id(v) for v in values):
        abort(400, f"'{field}' must be a list of positive integers")
    return sorted(set(values))
