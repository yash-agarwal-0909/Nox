import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import isfinite

from .config import Config, valid_repository
from .contact_policy import CONTACT_MODES, DISCORD_CHANNEL_MODES, SIP_FALLBACK_MODES


IDENTIFIER = re.compile(r"[0-9a-f]{32}")
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


class ControlError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ProviderRateLimit(ControlError):
    def __init__(self, channel: str, retry_after: str | None):
        super().__init__(f"{channel}_rate_limited", "The provider requested a delay before further requests")
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            try:
                date = parsedate_to_datetime(retry_after)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=UTC)
                delay = (date - datetime.now(UTC)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                delay = 60
        self.retry_after = max(1, delay) if isfinite(delay) else 60


@dataclass(frozen=True, slots=True)
class DelegationRequest:
    repository: str
    issues: tuple[int, ...]
    constraints: str
    idempotency_key: str
    contact: str = "local"

    @classmethod
    def parse(cls, data: dict, config: Config) -> "DelegationRequest":
        if data.keys() - {"op", "repository", "issues", "constraints", "idempotency_key", "policy", "contact"}:
            raise ControlError("invalid_request", "Unknown delegation field")
        repository = data.get("repository")
        if not valid_repository(repository):
            raise ControlError("invalid_request", "Repository must be a GitHub OWNER/REPO")

        issues = data.get("issues")
        if (
            not isinstance(issues, list) or not 1 <= len(issues) <= 100
            or any(type(issue) is not int or not 0 < issue <= (1 << 63) - 1 for issue in issues)
            or len(set(issues)) != len(issues)
        ):
            raise ControlError("invalid_request", "Provide 1 to 100 distinct positive issue numbers")
        key = data.get("idempotency_key")
        if not isinstance(key, str) or IDEMPOTENCY_KEY.fullmatch(key) is None:
            raise ControlError("invalid_request", "Provide a valid idempotency key of up to 128 characters")
        constraints = data.get("constraints", "")
        if not isinstance(constraints, str) or len(constraints) > 4096:
            raise ControlError("invalid_request", "Constraints must be text of at most 4096 characters")
        try:
            constraints.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ControlError("invalid_request", "Constraints must be valid UTF-8 text") from exc
        contact = data.get("contact", "local")
        if contact not in CONTACT_MODES:
            raise ControlError("invalid_contact_mode", f"Choose one contact mode from {', '.join(CONTACT_MODES)}")
        if contact != "local" and (not config.automatic or config.contact is None
                or (contact in DISCORD_CHANNEL_MODES and config.contact.discord_channel is None)
                or (contact in SIP_FALLBACK_MODES and config.contact.sip_destination is None)):
            raise ControlError("contact_not_configured", "The requested automatic contact channel has no owner approval")
        return cls(repository, tuple(issues), constraints, key, contact)
