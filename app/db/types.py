"""Custom SQLAlchemy column types: money in integer centimes and typed JSON.

Money is never stored or compared as float (steering §6): values are converted
to integer centimes for storage and back to ``Decimal`` on load. The JSON type
preserves ``Decimal``, ``date`` and ``datetime`` values so verified parameters
and audit corrections round-trip without losing precision.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Integer, Text, TypeDecorator

_TYPE_KEY = "__safqatek_type__"


class Money(TypeDecorator):
    """Store ``Decimal`` MAD amounts as integer centimes."""

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
            raise TypeError("Money value must be Decimal or int, never float.")
        amount = value if isinstance(value, Decimal) else Decimal(value)
        if not amount.is_finite():
            raise ValueError("Money value must be finite.")
        scaled = amount * Decimal(100)
        if scaled != scaled.to_integral_value():
            raise ValueError("Money value cannot have more than 2 decimals.")
        return int(scaled)

    def process_result_value(self, value: Any, dialect: Any) -> Decimal | None:
        if value is None:
            return None
        return Decimal(int(value)) / Decimal(100)

    def coerce_compared_value(self, op: Any, value: Any) -> Any:
        return self


def _encode(value: Any) -> Any:
    if isinstance(value, Decimal):
        return {_TYPE_KEY: "decimal", "value": str(value)}
    if isinstance(value, datetime):
        return {_TYPE_KEY: "datetime", "value": value.isoformat()}
    if isinstance(value, date):
        return {_TYPE_KEY: "date", "value": value.isoformat()}
    if isinstance(value, dict):
        return {
            _TYPE_KEY: "dict",
            "items": [[str(key), _encode(item)] for key, item in value.items()],
        }
    if isinstance(value, (list, tuple)):
        return {_TYPE_KEY: "list", "items": [_encode(item) for item in value]}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(f"Value of type {type(value).__name__} is not JSON-storable.")


def _decode(value: Any) -> Any:
    if isinstance(value, dict):
        tag = value.get(_TYPE_KEY)
        if tag == "decimal":
            return Decimal(value["value"])
        if tag == "datetime":
            return datetime.fromisoformat(value["value"])
        if tag == "date":
            return date.fromisoformat(value["value"])
        if tag == "dict":
            return {key: _decode(item) for key, item in value["items"]}
        if tag == "list":
            return [_decode(item) for item in value["items"]]
        return {key: _decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode(item) for item in value]
    return value


class TypedJSON(TypeDecorator):
    """JSON column preserving Decimal/date/datetime values on round-trip."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> str | None:
        if value is None:
            return None
        return json.dumps(_encode(value), ensure_ascii=False)

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if value is None or value == "":
            return None
        return _decode(json.loads(value))
