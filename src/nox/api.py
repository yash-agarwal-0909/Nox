import json
import re
import os
import socket
import socketserver
import sqlite3
import struct
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .adapters.base import RuntimeAdapter
from .backlog import parse_policy
from .config import Config, valid_repository
from .db import Store
from .models import IDENTIFIER, ControlError, DelegationRequest


MAX_MESSAGE_BYTES = 65536
PEER_CREDENTIALS = struct.Struct("3i")


def peer_uid(connection: socket.socket) -> int:
    value = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, PEER_CREDENTIALS.size)
    return PEER_CREDENTIALS.unpack(value)[1]


def encode_message(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"


def decode_message(line: bytes) -> dict:
    if len(line) > MAX_MESSAGE_BYTES or not line.endswith(b"\n"):
        raise ControlError("invalid_message", "Send one newline-terminated JSON object within the size limit")
    try:
        value = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ControlError("invalid_message", "Message must contain valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise ControlError("invalid_message", "Message must be a JSON object")
    return value


class ControlAPI:
    def __init__(self, config: Config, store: Store, runtime: RuntimeAdapter, wake: Callable[[], None] = lambda: None):
        self.config = config
        self.store = store
        self.runtime = runtime
        self.wake = wake
        self.instance_id = uuid4().hex

    def dispatch(self, request: dict) -> dict:
        operation = request.get("op")
        if operation == "health" and request.keys() == {"op"}:
            database_ready = self.store.ready()
            runtime_status = self.runtime.check_available()
            return {
                "ready": database_ready and runtime_status.available,
                "database_ready": database_ready,
                "runtime_hold": self.store.runtime_hold() if database_ready else None,
                "runtime": asdict(runtime_status),
                "instance_id": self.instance_id,
            }
        if operation == "delegate":
            delegation = DelegationRequest.parse(request, self.config)
            policy = None
            if "policy" in request:
                parse_policy(request["policy"], set(delegation.issues))
                policy = json.dumps(request["policy"], sort_keys=True, ensure_ascii=True)
            elif self.config.automatic:
                raise ControlError("missing_policy", "Automatic delegation requires approved paths and test argv for each issue")
            contact = None
            if delegation.contact != "local":
                contact = self.config.contact.approval(delegation.contact)
            result = self.store.submit(delegation, policy, contact, use_default_contact="contact" not in request)
            if result["created"] and policy is not None:
                self.wake()
            return result
        if operation == "list" and request.keys() == {"op"}:
            return {"delegations": self.store.delegations()}
        if operation == "wake" and request.keys() == {"op"} and self.config.automatic:
            self.wake()
            return {"scheduled": True}
        if (operation == "wake" and request.keys() == {"op", "after_runtime_recovery"}
                and request["after_runtime_recovery"] is True and self.config.automatic):
            if self.store.runtime_hold() == "auth_required" and not self.runtime.check_available().available:
                raise ControlError("auth_required", "Sign in to the configured coding CLI before releasing the automatic queue")
            reason = self.store.clear_runtime_hold()
            self.wake()
            return {"scheduled": True, "released_runtime_hold": reason}
        if operation == "status" and request.keys() == {"op", "delegation_id"}:
            delegation_id = request["delegation_id"]
            if not isinstance(delegation_id, str) or IDENTIFIER.fullmatch(delegation_id) is None:
                raise ControlError("invalid_request", "Invalid delegation ID")
            return self.store.status(delegation_id)
        if operation == "clarification" and request.keys() == {"op", "clarification_id"}:
            identifier = request["clarification_id"]
            if not isinstance(identifier, str) or IDENTIFIER.fullmatch(identifier) is None:
                raise ControlError("invalid_request", "Invalid clarification ID")
            return self.store.question(identifier)
        if operation == "answer" and request.keys() == {"op", "clarification_id", "job_id", "session_id", "choice", "confirmed"}:
            identifiers = (request["clarification_id"], request["job_id"])
            session = request["session_id"]
            if (any(not isinstance(item, str) or IDENTIFIER.fullmatch(item) is None for item in identifiers)
                    or not isinstance(session, str) or len(session) != 36 or request["confirmed"] is not True):
                raise ControlError("invalid_answer_request", "Provide the blocker, job and session IDs with explicit confirmation")
            result = self.store.answer(*identifiers, session, request["choice"])
            if result["accepted"]:
                self.wake()
            return result
        if operation == "job-control" and request.keys() == {"op", "job_id", "action", "reason", "priority", "confirmed"}:
            job_id, action, reason, priority = (request[key] for key in ("job_id", "action", "reason", "priority"))
            if (not isinstance(job_id, str) or not IDENTIFIER.fullmatch(job_id)
                    or action not in ("pause", "resume", "cancel", "prioritize")
                    or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300
                    or request["confirmed"] is not True
                    or (action == "prioritize" and (type(priority) is not int or not -1000 <= priority <= 1000))
                    or (action != "prioritize" and priority is not None)):
                raise ControlError("invalid_job_control", "Provide a job, explicit confirmation, and reason for the action")
            reason = valid_text(reason, 300)
            self.require_repository(self.store.job(job_id)["repository"])
            result = self.store.control_job(job_id, action, reason, priority)
            self.wake()
            return {key: result[key] for key in ("id", "status", "requested_action", "control_reason", "priority_override")}
        if operation == "decisions" and request.keys() == {"op", "repository"}:
            repo = self.require_repository(request["repository"])
            return {"repository": repo, "decisions": self.store.project_decisions(repo)}
        if operation == "decision" and request.keys() == {"op", "repository", "name", "decision", "confirmed"}:
            repo = self.require_repository(request["repository"])
            name, decision = request["name"], request["decision"]
            if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name) or request["confirmed"] is not True:
                raise ControlError("invalid_decision", "Provide a lowercase decision name and explicit confirmation")
            return self.store.set_decision(repo, name, valid_text(decision, 400) if decision is not None else None)
        if operation == "contact-snooze" and request.keys() == {"op", "channel", "until", "confirmed"}:
            channel, value = request["channel"], request["until"]
            if channel not in ("voice", "discord") or request["confirmed"] is not True:
                raise ControlError("invalid_snooze", "Select a channel and explicitly confirm the change")
            now = datetime.now(UTC)
            try:
                until = now if value is None else datetime.fromisoformat(value)
                if until.tzinfo is None or not now <= until <= now + timedelta(days=30):
                    raise ValueError
            except (TypeError, ValueError, OverflowError) as exc:
                raise ControlError("invalid_snooze", "Provide an ISO date with time zone up to 30 days ahead") from exc
            self.store.snooze(channel, until.timestamp())
            self.wake()
            return {"channel": channel, "until": until.isoformat() if value else None}
        raise ControlError("invalid_request", "Unknown operation or unexpected request fields")

    def require_repository(self, repository: object) -> str:
        if not isinstance(repository, str) or not valid_repository(repository):
            raise ControlError("invalid_request", "Repository must be a GitHub OWNER/REPO")
        return repository


def valid_text(value: object, limit: int) -> str:
    if isinstance(value, str) and 1 <= len(value.strip()) <= limit:
        try:
            value.encode("utf-8")
            return value.strip()
        except UnicodeEncodeError:
            pass
    raise ControlError("invalid_text", "Provide bounded, nonempty UTF-8 text")


class ControlHandler(socketserver.StreamRequestHandler):
    timeout = 3

    def handle(self) -> None:
        try:
            request = decode_message(self.rfile.readline(MAX_MESSAGE_BYTES + 1))
            response = {"ok": True, "result": self.server.api.dispatch(request)}
        except ControlError as exc:
            response = {"ok": False, "error": {"code": exc.code, "message": str(exc)}}
        except sqlite3.Error:
            response = {"ok": False, "error": {"code": "database_error", "message": "State is unavailable"}}
        except (ConnectionError, TimeoutError):
            return
        try:
            self.wfile.write(encode_message(response))
        except (ConnectionError, TimeoutError):
            pass


class ControlServer(socketserver.UnixStreamServer):
    timeout = 0.25

    def __init__(self, path: Path, api: ControlAPI):
        self.api = api
        super().__init__(str(path), ControlHandler)

    def verify_request(self, request: socket.socket, client_address: str) -> bool:
        try:
            return peer_uid(request) == os.geteuid()
        except OSError:
            return False


def request(path: Path, payload: dict, *, timeout: float = 25) -> dict:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(str(path))
            if peer_uid(client) != os.geteuid():
                raise ControlError("wrong_service_owner", "The control service must run as the calling user")
            client.sendall(encode_message(payload))
            with client.makefile("rb") as reader:
                response = decode_message(reader.readline(MAX_MESSAGE_BYTES + 1))
    except OSError as exc:
        raise ControlError("service_unavailable", "Could not connect to the local control socket or read its reply") from exc
    if response.get("ok") is True and isinstance(response.get("result"), dict):
        return response["result"]
    error = response.get("error")
    if response.get("ok") is False and isinstance(error, dict) and isinstance(error.get("code"), str):
        raise ControlError(error["code"], str(error.get("message", "Control request failed")))
    raise ControlError("invalid_message", "Invalid reply from the control service")
