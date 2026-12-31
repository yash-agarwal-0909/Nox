"""Validate connector discovery before sending requests to the Sprite gateway."""

import re
from urllib.parse import urlsplit


GATEWAY_ORIGIN = "http://sprite.internal"
GATEWAY_HOST = "sprite.internal"
DISCORD_PROVIDERS = ("discord", "custom_api", "custom-api", "custom")
GATEWAY_PATH = re.compile(r"/v1/gateway/([a-z_-]+)/[A-Za-z0-9_-]+/?")


def gateway_prefix(url: object, *providers: str) -> str:
    if not isinstance(url, str) or any(ord(character) <= 32 for character in url):
        raise ValueError("Expected a Sprite connector gateway URL")
    parsed = urlsplit(url)
    match = GATEWAY_PATH.fullmatch(parsed.path)
    if (parsed.scheme != "http" or parsed.netloc != GATEWAY_HOST or "?" in url or "#" in url
            or match is None or match.group(1) not in providers):
        raise ValueError("Expected a Sprite-internal HTTP connector gateway")
    return parsed.path.rstrip("/")
