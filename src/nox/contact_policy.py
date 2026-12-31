"""Owner-approved policy for automatic clarification delivery."""

import re
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SNOWFLAKE = re.compile(r"[1-9][0-9]{15,19}")
SIP_ADDRESS = re.compile(r"sip:[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]+(?::[0-9]+)?(?:;transport=(?:udp|tcp|tls))?")
DISCORD_CHANNEL_MODES = ("discord-channel", "discord-channel-then-voice")
SIP_FALLBACK_MODES = ("discord-then-voice", "discord-channel-then-voice")
CONTACT_MODES = ("local", "discord", "discord-channel", *SIP_FALLBACK_MODES)
Channel = Literal["discord", "voice"]


@dataclass(frozen=True, slots=True)
class ContactPolicy:
    discord_recipient: str = field(repr=False)
    timezone: ZoneInfo
    window_start: time
    window_end: time
    sip_destination: str | None = field(default=None, repr=False)
    messages_per_day: int = 3
    calls_per_day: int = 1
    cooldown_minutes: int = 15
    reply_minutes: int = 15
    discord_channel: str | None = None
    default_mode: str | None = None

    @classmethod
    def parse(cls, data: object) -> "ContactPolicy":
        required = {"discord_recipient", "timezone"}
        window_fields = {"window_start", "window_end"}
        limits = {"messages_per_day": (3, 1, 10), "calls_per_day": (1, 1, 3),
                  "cooldown_minutes": (15, 1, 120), "reply_minutes": (15, 2, 30)}
        if (not isinstance(data, dict) or not required <= data.keys()
                or data.keys() - required - window_fields - limits.keys() - {"sip_destination", "all_day", "discord_channel", "default_mode"}):
            raise ValueError("contact requires discord_recipient and timezone")
        all_day = data.get("all_day", False)
        if type(all_day) is not bool:
            raise ValueError("contact.all_day must be a boolean")
        if all_day and data.keys() & window_fields or not all_day and not window_fields <= data.keys():
            raise ValueError("contact requires either all_day or both window_start and window_end")
        recipient, destination = data["discord_recipient"], data.get("sip_destination")
        discord_channel = data.get("discord_channel")
        if not isinstance(recipient, str) or not SNOWFLAKE.fullmatch(recipient):
            raise ValueError("contact.discord_recipient must be a Discord user ID string")
        if discord_channel is not None and (not isinstance(discord_channel, str) or not SNOWFLAKE.fullmatch(discord_channel)):
            raise ValueError("contact.discord_channel must be a Discord channel ID string")
        if destination is not None and (not isinstance(destination, str) or not SIP_ADDRESS.fullmatch(destination)):
            raise ValueError("contact.sip_destination must be the full allowlisted sip: address")
        try:
            zone = ZoneInfo(data["timezone"])
        except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
            raise ValueError("contact.timezone must be an available IANA time zone") from exc
        boundaries = [time.min, time.min]
        if not all_day:
            for index, name in enumerate(("window_start", "window_end")):
                value = data[name]
                if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
                    raise ValueError(f"contact.{name} must be an HH:MM string")
                boundaries[index] = time.fromisoformat(value)
            if boundaries[0] == boundaries[1]:
                raise ValueError("contact window boundaries must differ")
        amounts = {}
        for name, (default, minimum, maximum) in limits.items():
            value = data.get(name, default)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"contact.{name} must be an integer from {minimum} to {maximum}")
            amounts[name] = value
        policy = cls(recipient, zone, *boundaries, sip_destination=destination, discord_channel=discord_channel,
                     default_mode=data.get("default_mode"), **amounts)
        if "default_mode" in data and not policy.supports(data["default_mode"]):
            raise ValueError("contact.default_mode must name a configured contact mode")
        return policy

    def supports(self, mode: object) -> bool:
        return (mode in CONTACT_MODES
                and (mode not in DISCORD_CHANNEL_MODES or self.discord_channel is not None)
                and (mode not in SIP_FALLBACK_MODES or self.sip_destination is not None))

    @property
    def effective_default(self) -> str:
        if self.default_mode is not None:
            return self.default_mode
        discord = "discord-channel" if self.discord_channel else "discord"
        return f"{discord}-then-voice" if self.sip_destination else discord

    def permits_time(self, now: float) -> bool:
        if self.window_start == self.window_end:
            return True  # Explicit all-day approval uses midnight for both daily budget boundaries.
        local = datetime.fromtimestamp(now, self.timezone).time()
        if self.window_start < self.window_end:
            return self.window_start <= local < self.window_end
        return local >= self.window_start or local < self.window_end

    def approval(self, mode: str) -> dict[str, str]:
        approval = {"mode": mode, "discord": self.discord_recipient}
        if mode in DISCORD_CHANNEL_MODES and self.discord_channel is not None:
            approval["discord_channel"] = self.discord_channel
        if mode in SIP_FALLBACK_MODES and self.sip_destination is not None:
            approval["voice"] = self.sip_destination
        return approval
