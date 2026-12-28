"""Helpers for displaying branch names."""

import re


def branch_display_name(branch: str) -> str:
    """Turn the final component of a branch name into a display name."""
    name = re.sub(r"[-_]+", " ", branch.rsplit("/", 1)[-1]).strip()
    if not name:
        raise ValueError("branch must have a nonblank display name")
    return name[0].upper() + name[1:]
