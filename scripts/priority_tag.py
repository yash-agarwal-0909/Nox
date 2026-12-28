def format_priority_tag(priority: int) -> str:
    """Format an integer priority from 1 through 5 as a tag."""
    if isinstance(priority, bool) or not isinstance(priority, int) or not 1 <= priority <= 5:
        raise ValueError("priority must be an integer from 1 through 5")
    return f"P{priority}"
