"""Authenticate and parse Telnyx Call Control callback envelopes."""

import base64
import binascii
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .models import ControlError


MAX_WEBHOOK_BYTES = 65536
MAX_CLOCK_SKEW = 300
# DER SubjectPublicKeyInfo prefix for a 32-byte Ed25519 public key (RFC 8410).
ED25519_PUBLIC_KEY_PREFIX = bytes.fromhex("302a300506032b6570032100")


@dataclass(frozen=True, slots=True)
class CallEvent:
    id: str
    type: str
    occurred_at: datetime
    call_control_id: str
    connection_id: str
    client_state: str | None
    hangup_cause: str | None = None
    sip_hangup_cause: str | None = None
    stream_failure: str | None = None


class TelnyxWebhook:
    def __init__(self, public_key: str):
        try:
            self.public_key_der = ED25519_PUBLIC_KEY_PREFIX + decode_base64(public_key, 32)
        except (TypeError, ValueError) as exc:
            raise ControlError("telnyx_public_key_invalid", "Expected the Telnyx account's base64 public key") from exc

    def parse(self, body: bytes, timestamp: str | None, signature: str | None, *, now: float | None = None) -> CallEvent:
        if not body or len(body) > MAX_WEBHOOK_BYTES:
            raise ControlError("telnyx_webhook_body_invalid", "Telnyx callback body is missing or too large")
        self.authenticate(body, timestamp, signature, now=now)
        return parse_call_event(body)

    def authenticate(self, body: bytes, timestamp: str | None, signature: str | None, *, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if not timestamp or not re.fullmatch(r"[0-9]{1,12}", timestamp) or abs(now - int(timestamp)) > MAX_CLOCK_SKEW:
            raise ControlError("telnyx_webhook_timestamp_invalid", "Telnyx callback timestamp is outside the replay window")
        try:
            signature_bytes = decode_base64(signature or "", 64)
        except (TypeError, ValueError) as exc:
            raise ControlError("telnyx_webhook_signature_invalid", "Telnyx callback signature is missing or malformed") from exc
        signed = timestamp.encode("ascii") + b"|" + body
        if not verify_ed25519(self.public_key_der, signed, signature_bytes):
            raise ControlError("telnyx_webhook_signature_invalid", "Telnyx callback signature did not verify")


def decode_base64(value: str, size: int) -> bytes:
    if len(value) != 4 * ((size + 2) // 3):
        raise ValueError("Unexpected base64 length")
    try:
        decoded = base64.b64decode(value, validate=True)
    except binascii.Error as exc:
        raise ValueError("Invalid base64") from exc
    if len(decoded) != size:
        raise ValueError("Unexpected decoded length")
    return decoded


def verify_ed25519(public_key: bytes, message: bytes, signature: bytes) -> bool:
    # OpenSSL needs seekable inputs for Ed25519 verification. Keep the callback in memory.
    try:
        with (
            os.fdopen(os.memfd_create("telnyx-key"), "w+b") as key_file,
            os.fdopen(os.memfd_create("telnyx-body"), "w+b") as body_file,
            os.fdopen(os.memfd_create("telnyx-signature"), "w+b") as signature_file,
        ):
            for file, content in ((key_file, public_key), (body_file, message), (signature_file, signature)):
                file.write(content)
                file.seek(0)
            key_fd, body_fd, signature_fd = key_file.fileno(), body_file.fileno(), signature_file.fileno()
            result = subprocess.run(
                ["openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-rawin",
                 "-inkey", f"/proc/self/fd/{key_fd}", "-in", f"/proc/self/fd/{body_fd}",
                 "-sigfile", f"/proc/self/fd/{signature_fd}"],
                pass_fds=(key_fd, body_fd, signature_fd), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False,
            )
    except (AttributeError, OSError, subprocess.TimeoutExpired) as exc:
        raise ControlError("telnyx_webhook_verifier_unavailable", "OpenSSL could not verify the Telnyx callback") from exc
    return result.returncode == 0


def parse_call_event(body: bytes) -> CallEvent:
    try:
        event = json.loads(body.decode("utf-8"))["data"]
        payload = event["payload"]
        event_id = str(UUID(event["id"]))
        occurred_at = datetime.fromisoformat(event["occurred_at"])
        event_type = event["event_type"]
        call_id = payload["call_control_id"]
        connection_id = payload["connection_id"]
        client_state = payload.get("client_state")
        if (
            event["record_type"] != "event" or occurred_at.tzinfo is None
            or not re.fullmatch(r"(?:call|streaming)\.[a-z_]+(?:\.[a-z_]+)*", event_type)
            or not re.fullmatch(r"[A-Za-z0-9:_.=-]{1,256}", call_id)
            or not re.fullmatch(r"[0-9]{1,24}", connection_id)
            or (client_state is not None and not re.fullmatch(r"[A-Za-z0-9+/=]{0,512}", client_state))
        ):
            raise ValueError("Unexpected callback fields")
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        raise ControlError("telnyx_webhook_event_invalid", "Expected a Telnyx Call Control v2 event") from exc
    cause = payload.get("hangup_cause")
    sip_cause = payload.get("sip_hangup_cause")
    stream_failure = payload.get("failure_reason")
    if type(sip_cause) is int:
        sip_cause = str(sip_cause)
    return CallEvent(
        event_id, event_type, occurred_at, call_id, connection_id, client_state,
        cause if isinstance(cause, str) and re.fullmatch(r"[a-z0-9_]{1,48}", cause) else None,
        sip_cause if isinstance(sip_cause, str) and re.fullmatch(r"[1-6][0-9]{2}", sip_cause) else None,
        stream_failure if isinstance(stream_failure, str) and re.fullmatch(r"[a-z0-9_]{1,48}", stream_failure) else None,
    )
