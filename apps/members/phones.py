"""Ghana phone-number validation shared by member registration forms.

The stored value is left as the operator typed it (after trimming). Validation
accepts the two formats commonly printed on papers in Ghana:
``0XXXXXXXXX`` and ``+233XXXXXXXXX``. Spaces, brackets and hyphens are ignored
while checking, but are not silently rewritten.
"""

from __future__ import annotations

import re

from django.core.exceptions import ValidationError

_STRIP = re.compile(r"[\s()-]")
_LOCAL = re.compile(r"^0[235][0-9]{8}$")
_INTERNATIONAL = re.compile(r"^\+233[235][0-9]{8}$")
_COUNTRY_CODE_00 = re.compile(r"^00233[235][0-9]{8}$")

MESSAGE = "Enter a valid Ghana phone number, for example 0241234567 or +233241234567."


def normalise_for_check(value: str) -> str:
    """Remove presentation characters before applying the Ghana formats."""
    return _STRIP.sub("", (value or "").strip())


def is_valid_ghana_phone(value: str) -> bool:
    candidate = normalise_for_check(value)
    return bool(
        _LOCAL.fullmatch(candidate)
        or _INTERNATIONAL.fullmatch(candidate)
        or _COUNTRY_CODE_00.fullmatch(candidate)
    )


def validate_ghana_phone(value: str, *, label: str = "Phone number") -> str:
    """Return the trimmed value or raise a field-friendly validation error."""
    trimmed = (value or "").strip()
    if trimmed and not is_valid_ghana_phone(trimmed):
        raise ValidationError(f"{label}: {MESSAGE}")
    return trimmed
