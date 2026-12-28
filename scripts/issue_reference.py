"""Parse short GitHub issue references."""


def parse_issue_reference(value: str) -> int:
    """Return the positive issue number in a short reference."""
    reference = value.strip()
    if reference.startswith("#"):
        reference = reference[1:]
    if not reference or any(char < "0" or char > "9" for char in reference):
        raise ValueError("Invalid issue reference")
    number = int(reference)
    if number == 0:
        raise ValueError("Issue number must be positive")
    return number
