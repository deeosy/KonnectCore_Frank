"""Unicode-aware validation for person names used across member workflows."""
from __future__ import annotations

from django.core.exceptions import ValidationError

ALLOWED_PUNCTUATION = {" ", "'", "’", ".", "-", "_"}
MESSAGE = "can contain letters, numbers, spaces, apostrophes, hyphens and full stops only."


def validate_person_name(value: str, label: str) -> str:
    """Return the trimmed name or raise a field-friendly validation error."""
    name = (value or "").strip()
    if not name:
        return name
    if not name[0].isalnum() or any(
        not (character.isalnum() or character in ALLOWED_PUNCTUATION)
        for character in name
    ):
        raise ValidationError(f"{label} {MESSAGE}")
    return name
