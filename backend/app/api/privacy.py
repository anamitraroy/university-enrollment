"""Masking of student personal data for users who are not allowed to see it (analysts)."""

import re


def mask_name(first: str, last: str) -> str:
    return f"{first[:1]}. {last[:1]}." if first or last else "–"


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}•••@{domain}" if domain else "•••"


def mask_student_number(number: str) -> str:
    """STU-100001 -> STU-1•••01: enough to tell rows apart, not enough to identify the student."""
    m = re.match(r"^(\D*\d)(\d*)(\d{2})$", number)
    return f"{m.group(1)}•••{m.group(3)}" if m else "•••"
