"""API helpers: uniform JSON envelopes, errors, validation, pagination and JSON encoding."""
from __future__ import annotations

import math
import re
from datetime import date, datetime

from flask import jsonify, request
from flask.json.provider import DefaultJSONProvider


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "bad_request", details=None):
        super().__init__(message)
        self.message, self.status, self.code, self.details = message, status, code, details


class FineJSONProvider(DefaultJSONProvider):
    """ISO-8601 dates (UTC 'Z' suffix for datetimes) and NaN/inf -> null."""
    sort_keys = False

    @staticmethod
    def default(o):
        if isinstance(o, datetime):
            return o.replace(microsecond=0).isoformat() + "Z"
        if isinstance(o, date):
            return o.isoformat()
        if isinstance(o, (set, tuple)):
            return list(o)
        return DefaultJSONProvider.default(o)

    def dumps(self, obj, **kwargs):
        return super().dumps(_clean_floats(obj), **kwargs)


def _clean_floats(obj):
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {k: _clean_floats(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_floats(v) for v in obj]
    return obj


def ok(data=None, status: int = 200, **meta):
    body = {"data": data}
    if meta:
        body["meta"] = meta
    resp = jsonify(body)
    resp.status_code = status
    return resp


def body_json() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        if request.data:
            raise ApiError("Request body must be valid JSON.", 400, "invalid_json")
        return {}
    if not isinstance(data, dict):
        raise ApiError("JSON body must be an object.", 400, "invalid_json")
    return data


def pagination_args(default_per_page: int = 25, max_per_page: int = 200) -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(max_per_page, max(1, int(request.args.get("per_page", default_per_page))))
    except ValueError:
        raise ApiError("page and per_page must be integers.", 400, "invalid_pagination")
    return page, per_page


def page_meta(pagination) -> dict:
    return {"page": pagination.page, "per_page": pagination.per_page, "total": pagination.total,
            "pages": pagination.pages}


# ------------------------------------------------------------------ validation
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.\-^=_]{0,31}$")


def v_str(data: dict, key: str, required: bool = False, default=None, max_len: int = 200, choices=None):
    val = data.get(key, default)
    if val is None or (isinstance(val, str) and val.strip() == ""):
        if required:
            raise ApiError(f"'{key}' is required.", 422, "validation_error", {key: "required"})
        return default
    if not isinstance(val, str):
        val = str(val)
    val = val.strip()
    if len(val) > max_len:
        raise ApiError(f"'{key}' is too long (max {max_len}).", 422, "validation_error", {key: "too long"})
    if choices and val not in choices:
        raise ApiError(f"'{key}' must be one of: {', '.join(map(str, choices))}.", 422, "validation_error", {key: "invalid choice"})
    return val


def v_num(data: dict, key: str, required: bool = False, default=None, lo=None, hi=None, integer: bool = False):
    val = data.get(key, default)
    if val is None or val == "":
        if required:
            raise ApiError(f"'{key}' is required.", 422, "validation_error", {key: "required"})
        return default
    try:
        num = int(val) if integer else float(val)
    except (TypeError, ValueError):
        raise ApiError(f"'{key}' must be a number.", 422, "validation_error", {key: "not a number"})
    if isinstance(num, float) and (math.isnan(num) or math.isinf(num)):
        raise ApiError(f"'{key}' must be finite.", 422, "validation_error", {key: "not finite"})
    if lo is not None and num < lo or hi is not None and num > hi:
        raise ApiError(f"'{key}' must be between {lo} and {hi}.", 422, "validation_error", {key: "out of range"})
    return num


def v_date(data: dict, key: str, required: bool = False, default=None):
    val = data.get(key, default)
    if val in (None, ""):
        if required:
            raise ApiError(f"'{key}' is required.", 422, "validation_error", {key: "required"})
        return default
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError:
        raise ApiError(f"'{key}' must be an ISO date (YYYY-MM-DD).", 422, "validation_error", {key: "invalid date"})


def v_symbol(value, key: str = "symbol") -> str:
    s = str(value or "").strip().upper()
    if not _SYMBOL.match(s):
        raise ApiError(f"'{key}' is not a valid symbol.", 422, "validation_error", {key: "invalid symbol"})
    return s


def v_symbols(data: dict, key: str = "symbols", min_n: int = 1, max_n: int = 30) -> list[str]:
    raw = data.get(key) or []
    if isinstance(raw, str):
        raw = [x for x in raw.replace(";", ",").split(",") if x.strip()]
    if not isinstance(raw, list):
        raise ApiError(f"'{key}' must be a list.", 422, "validation_error", {key: "not a list"})
    syms = list(dict.fromkeys(v_symbol(x, key) for x in raw))
    if not min_n <= len(syms) <= max_n:
        raise ApiError(f"Provide between {min_n} and {max_n} symbols.", 422, "validation_error", {key: "count"})
    return syms
