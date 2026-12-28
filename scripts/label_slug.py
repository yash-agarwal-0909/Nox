"""Helpers for normalizing labels."""


def normalize_label(label: str) -> str:
    """Trim and lowercase a label, replacing whitespace runs with hyphens."""
    words = label.split()
    if not words:
        raise ValueError("label must not be blank")
    return "-".join(words).lower()
