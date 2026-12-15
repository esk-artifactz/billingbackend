import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from flask import abort, request

GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def _json_value(value):
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(IST).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return float(value) if isinstance(value, Decimal) else value


def serialize(row):
    return {k: _json_value(v) for k, v in row.items()}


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


def optional_string_field(data, field, max_len):
    value = data.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        abort(400, f"'{field}' must be a string")
    return string_field(data, field, max_len)


def gstin_field(data, field="gstin"):
    gstin = optional_string_field(data, field, 15)
    if gstin and not GSTIN_PATTERN.match(gstin.upper()):
        abort(400, f"'{field}' must be a valid 15-character GSTIN")
    return gstin and gstin.upper()


def date_field(data, field, required=True):
    value = data.get(field)
    if value is None and not required:
        return None
    try:
        if isinstance(value, str) and len(value) == 10:
            return date.fromisoformat(value)
    except ValueError:
        pass
    abort(400, f"'{field}' is required and must be a date in YYYY-MM-DD format")


def date_range_args():
    to_date = date_field(request.args, "to_date", required=False)
    from_date = date_field(request.args, "from_date", required=False) or to_date
    today = datetime.now(IST).date()
    from_date, to_date = from_date or today, to_date or today
    if from_date > to_date:
        abort(400, "'from_date' cannot be after 'to_date'")
    return from_date, to_date


def bool_field(data, field, default=None):
    if field not in data and default is not None:
        return default
    if not isinstance(data.get(field), bool):
        abort(400, f"'{field}' is required and must be a boolean")
    return data[field]


def decimal_field(data, field, max_value, places, default=None):
    if field not in data and default is not None:
        return default
    value = data.get(field)
    number = Decimal(str(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if number is None or not number.is_finite() or not 0 <= number <= max_value or number.as_tuple().exponent < -places:
        abort(400, f"'{field}' is required and must be a number between 0 and {max_value} with at most {places} decimals")
    return number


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
