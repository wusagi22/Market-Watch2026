"""Structured validation errors for pattern search."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PatternSearchError(Exception):
    code: str
    message: str
    error_field: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.error_field is not None:
            payload["field"] = self.error_field
        if self.details:
            payload["details"] = self.details
        return payload


def validation_error(
    code: str,
    message: str,
    *,
    field: str | None = None,
    **details: Any,
) -> PatternSearchError:
    return PatternSearchError(code=code, message=message, error_field=field, details=details)
