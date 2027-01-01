"""One bounded Telnyx SIP call with a Deepgram prompt and transcription."""

import argparse
import asyncio
import base64
import errno
import io
import json
import os
import re
import secrets
import sqlite3
import stat
import tomllib
import wave
from dataclasses import dataclass, field
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout, TraceConfig, WSServerHandshakeError, WSMsgType, web

from .adapters.codex import RuntimeFailure
from .commands import run_command
from .config import Config, ConfigError, default_config_path
from .contact_policy import SIP_ADDRESS
from .models import ControlError, ProviderRateLimit
from .sprite_connectors import GATEWAY_ORIGIN, gateway_prefix
from .telnyx_webhook import MAX_WEBHOOK_BYTES, TelnyxWebhook
from .voice_clarification import VoiceQuestion, read_question


PROMPT = "This is a voice test. Your answer will be transcribed. Please say either blue or green, then hang up."
CONFIRMATION_PROMPT = (
    "Your answer will be transcribed. Should the agent confirm future answers by text or during the call? "
    "Say text or call, then hang up."
)
RATE = 8000
CALL_LIMIT = 30
MAX_AUDIO = RATE * CALL_LIMIT
# Allow up to 20 seconds of playback within the 30-second connected call.
MAX_PROMPT_PCM_BYTES = RATE * 2 * (CALL_LIMIT - 10)
ROUTE_HEADER = "X-Personal-Agent-Voice-Check"
STREAM_AUTH_HEADER = "X-Telnyx-Streaming-Auth-Token"
RING_LIMIT = 20
TELEPHONY_CODECS = {"PCMU": "mulaw", "MULAW": "mulaw", "PCMA": "alaw", "ALAW": "alaw"}


def media_format_details(value: object) -> dict:
    if not isinstance(value, dict):
        return {"encoding": None, "sample_rate": None, "channels": None}
    encoding = value.get("encoding")
    name = encoding.upper() if isinstance(encoding, str) else ""
    known = TELEPHONY_CODECS.keys() | {"OPUS", "G722", "AMR-WB", "L16"}
    rate, channels = value.get("sample_rate"), value.get("channels")
    # G.711's RTP formats are mono at 8 kHz. Some gateways omit channel count.
    return {
        "encoding": name if name in known else "unrecognized",
        "sample_rate": int(str(rate)) if re.fullmatch(r"[0-9]{1,6}", str(rate)) else None,
        "channels": 1 if channels is None and name in TELEPHONY_CODECS
        else int(str(channels)) if re.fullmatch(r"[0-9]{1,2}", str(channels)) else None,
    }


@dataclass(frozen=True, repr=False)
class Settings:
    connection_id: str
    from_number: str
    destination: str
    webhook: str
    public_key: str
    receiver_port: int = 8080

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise ValueError("permissions")
                data = tomllib.load(file)
            destination = data["sip_destination"]
            if isinstance(destination, str) and not destination.startswith("sip:") and ":" not in destination:
                destination = "sip:" + destination
            if not SIP_ADDRESS.fullmatch(destination):
                raise ValueError("SIP destination")
            webhook = urlsplit(data["webhook_url"])
            if (webhook.scheme != "https" or not webhook.hostname or webhook.username is not None
                    or webhook.port not in (None, 443) or webhook.query or webhook.fragment
                    or not re.fullmatch(r"/[A-Za-z0-9_./-]*", webhook.path or "/")
                    or any(part in {".", ".."} for part in webhook.path.split("/"))):
                raise ValueError("HTTPS webhook")
            if not re.fullmatch(r"[0-9]{1,24}", data["connection_id"]):
                raise ValueError("application ID")
            if not re.fullmatch(r"\+[1-9][0-9]{6,14}", data["from_number"]):
                raise ValueError("caller number")
            port = data.get("receiver_port", 8080)
            if type(port) is not int or not 1024 <= port <= 65535:
                raise ValueError("receiver port")
            return cls(data["connection_id"], data["from_number"], destination,
                       data["webhook_url"], data["telnyx_public_key"], port)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ControlError("voice_config_invalid", "Check the owner-only Sprite voice settings") from exc


def gateway(provider: str) -> str:
    result = run_command(["sprite-env", "connectors", "find", provider], timeout=15)
    try:
        discovery = json.loads(result.stdout)
        if result.exit_code == 0 and discovery["match"] == "connected":
            return GATEWAY_ORIGIN + gateway_prefix(discovery["connector"]["gateway_base_url"], provider)
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    raise ControlError("voice_connector_unavailable", f"The {provider} Sprite gateway is unavailable")


async def post(client: ClientSession, url: str, limit: int, *, operation: str, **kwargs) -> bytes:
    async with client.post(url, allow_redirects=False, **kwargs) as response:
        if response.status == 429:
            raise ProviderRateLimit("voice", response.headers.get("Retry-After"))
        if response.status != 200:
            raise ControlError("voice_gateway_rejected", f"{operation} returned HTTP {response.status}")
        body = bytearray()
        async for block in response.content.iter_chunked(8192):
            body.extend(block)
            if len(body) > limit:
                raise ControlError("voice_gateway_response_too_large", f"{operation} response exceeded {limit} bytes")
        return bytes(body)


async def verify_speech() -> None:
    deepgram = await asyncio.to_thread(gateway, "deepgram")
    async with ClientSession(timeout=ClientTimeout(total=15)) as client:
        pcm = await post(
            client, deepgram + "/v1/speak?model=aura-2-thalia-en&encoding=linear16&sample_rate=8000&container=none",
            MAX_PROMPT_PCM_BYTES, operation="Deepgram setup synthesis", json={"text": "NOX voice setup check."},
        )
        wav = make_prompt_wav(pcm)
        raw = await post(
            client, deepgram + "/v1/listen?model=nova-3", 65536,
            operation="Deepgram setup transcription", data=wav, headers={"Content-Type": "audio/wav"},
        )
        try:
            transcript = json.loads(raw)["results"]["channels"][0]["alternatives"][0]["transcript"]
            if isinstance(transcript, str) and transcript.strip():
                return
        except (ValueError, KeyError, IndexError, TypeError):
            pass
        raise ControlError("voice_setup_transcription_failed", "Deepgram did not transcribe the setup phrase")


@dataclass
class Call:
    settings: Settings = field(repr=False)
    webhook: TelnyxWebhook = field(repr=False)
    events: sqlite3.Connection = field(repr=False)
    client_state: str = field(default_factory=lambda: base64.b64encode(os.urandom(24)).decode(), repr=False)
    nonce: str = field(default_factory=secrets.token_hex, repr=False)
    stream_token: str = field(default_factory=secrets.token_hex, repr=False)
    route_check: str = field(default_factory=secrets.token_hex, repr=False)
    audio: bytearray = field(default_factory=bytearray, repr=False)
    prompt: bytes = field(default=b"", repr=False)
    call_control_id: str | None = field(default=None, repr=False)
    call_known: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    hung_up: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    media_done: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    connected: bool = False
    fetched_prompt: bool = False
    dial_started: bool = False
    stream_outcome: str = "not_connected"
    offered_media_format: dict | None = None
    transcription_encoding: str | None = None
    hangup_details: dict[str, dict] = field(default_factory=dict, repr=False)
    stream_failures: dict[str, str] = field(default_factory=dict, repr=False)

    @property
    def scope_path(self) -> str:
        return "/nox-voice/" + self.nonce

    @property
    def origin(self) -> str:
        return "https://" + urlsplit(self.settings.webhook).netloc

    @property
    def stream_url(self) -> str:
        return "wss://" + urlsplit(self.origin).netloc + self.scope_path + "/media"

    def dial_request(self) -> dict:
        return {
            "connection_id": self.settings.connection_id,
            "from": self.settings.from_number,
            "to": self.settings.destination,
            "webhook_url": self.settings.webhook,
            "webhook_url_method": "POST",
            "client_state": self.client_state,
            "audio_url": self.origin + self.scope_path + "/prompt.wav",
            "stream_url": self.stream_url,
            "stream_auth_token": self.stream_token,
            "stream_establish_before_call_originate": True,
            "stream_track": "inbound_track",
            "stream_codec": "PCMU",
            "preferred_codecs": "PCMU,PCMA",
            "enable_reconnect": False,
            "timeout_secs": RING_LIMIT,
            "retry_on_timeout": False,
            "time_limit_secs": CALL_LIMIT,
        }

    async def route_ready(self, request: web.Request) -> web.Response:
        if not secrets.compare_digest(request.headers.get(ROUTE_HEADER, "").encode(), self.route_check.encode()):
            raise web.HTTPNotFound()
        return web.Response(status=204, headers={ROUTE_HEADER: self.route_check})

    async def offer_prompt(self, request: web.Request) -> web.Response:
        if not self.prompt:
            raise web.HTTPNotFound()
        self.fetched_prompt = True
        return web.Response(body=self.prompt, content_type="audio/wav", headers={"Cache-Control": "no-store"})

    async def callback(self, request: web.Request) -> web.Response:
        raw = await request.read()
        try:
            event = await asyncio.to_thread(
                self.webhook.parse, raw, request.headers.get("telnyx-timestamp"),
                request.headers.get("telnyx-signature-ed25519"),
            )
        except ControlError as exc:
            if exc.code == "telnyx_webhook_event_invalid":
                # Signed ancillary notifications can omit call scope fields.
                return web.Response()
            raise web.HTTPForbidden() from None
        if event.connection_id != self.settings.connection_id:
            return web.Response()
        if self.call_control_id is None and event.client_state != self.client_state:
            return web.Response()
        if self.call_control_id is not None and event.call_control_id != self.call_control_id:
            return web.Response()
        with self.events:
            self.events.execute(
                "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?)",
                (event.id, event.call_control_id, event.type, event.occurred_at.isoformat()),
            )
        if event.type == "call.hangup":
            self.hangup_details.setdefault(event.call_control_id, {
                "hangup_cause": event.hangup_cause, "sip_hangup_cause": event.sip_hangup_cause,
            })
            if event.call_control_id == self.call_control_id:
                self.hung_up.set()
        if event.type == "streaming.failed" and event.stream_failure:
            self.stream_failures.setdefault(event.call_control_id, event.stream_failure)
        return web.Response()

    async def stream(self, request: web.Request) -> web.WebSocketResponse:
        timestamp = request.headers.get("telnyx-timestamp")
        signature = request.headers.get("telnyx-signature-ed25519")
        try:
            if timestamp is not None or signature is not None:
                await asyncio.to_thread(self.webhook.authenticate, self.stream_url.encode(), timestamp, signature)
            else:
                supplied = request.headers.get(STREAM_AUTH_HEADER, "").encode()
                if not secrets.compare_digest(supplied, self.stream_token.encode()):
                    raise ControlError("voice_stream_token_invalid", "Incorrect media stream authentication token")
        except ControlError:
            if self.dial_started and not self.connected:
                self.stream_outcome = "signature_rejected"
            probe = secrets.compare_digest(request.headers.get(ROUTE_HEADER, "").encode(), self.route_check.encode())
            raise web.HTTPForbidden(headers={ROUTE_HEADER: self.route_check} if probe else None) from None
        if self.connected:
            raise web.HTTPConflict()
        self.connected = True
        socket = web.WebSocketResponse(max_msg_size=8192)
        await socket.prepare(request)
        self.stream_outcome = "connected_without_start"
        stream_id = None
        try:
            async with asyncio.timeout(RING_LIMIT + CALL_LIMIT + 5):
                async for message in socket:
                    if message.type != WSMsgType.TEXT:
                        break
                    packet = json.loads(message.data)
                    kind = packet.get("event")
                    if kind == "start" and stream_id is None:
                        start = packet["start"]
                        self.offered_media_format = media_format_details(start.get("media_format"))
                        await asyncio.wait_for(self.call_known.wait(), timeout=6)
                        if (start["call_control_id"] != self.call_control_id
                                or start.get("client_state") not in (None, self.client_state)):
                            self.stream_outcome = "call_correlation_rejected"
                            await socket.close(code=1008)
                            break
                        media_format = self.offered_media_format
                        codec = TELEPHONY_CODECS.get(media_format["encoding"])
                        if codec is None or media_format["sample_rate"] != RATE or media_format["channels"] != 1:
                            self.stream_outcome = "unexpected_media_format"
                            await socket.close(code=1008)
                            break
                        self.transcription_encoding = codec
                        stream_id = packet["stream_id"]
                        self.stream_outcome = "started_without_audio"
                    elif kind == "media" and stream_id and packet.get("stream_id") == stream_id:
                        frame = packet["media"]
                        if frame["track"] == "inbound":
                            audio = base64.b64decode(frame["payload"], validate=True)
                            self.audio.extend(audio[:MAX_AUDIO - len(self.audio)])
                            if self.audio:
                                self.stream_outcome = "received_audio"
                    elif kind == "stop":
                        break
        except TimeoutError:
            self.stream_outcome = "timed_out"
            await socket.close(code=1007)
        except (ValueError, TypeError, KeyError, AttributeError):
            self.stream_outcome = "malformed_frame"
            await socket.close(code=1007)
        finally:
            self.media_done.set()
        return socket

    def application(self) -> web.Application:
        app = web.Application(client_max_size=MAX_WEBHOOK_BYTES)
        path = urlsplit(self.settings.webhook).path or "/"
        app.router.add_get(path, self.route_ready)
        app.router.add_post(path, self.callback)
        app.router.add_get(self.scope_path + "/prompt.wav", self.offer_prompt)
        app.router.add_get(self.scope_path + "/media", self.stream)
        return app


def make_prompt_wav(pcm: bytes) -> bytes:
    if not 0 < len(pcm) <= MAX_PROMPT_PCM_BYTES or len(pcm) % 2 or pcm.startswith(b"RIFF"):
        raise ControlError("voice_prompt_invalid", "Expected short headerless 8 kHz mono PCM audio")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    return buffer.getvalue()


async def verify_public_media(client: ClientSession, call: Call) -> None:
    call.call_control_id = "fixture-call"
    call.call_known.set()
    try:
        async with client.ws_connect(
            call.stream_url, headers={STREAM_AUTH_HEADER: call.stream_token},
        ) as socket:
            await socket.send_json({
                "event": "start", "stream_id": "fixture-stream",
                "start": {"call_control_id": "fixture-call", "media_format": {
                    "encoding": "PCMU", "sample_rate": RATE, "channels": 1,
                }},
            })
            await socket.send_json({
                "event": "media", "stream_id": "fixture-stream",
                "media": {"track": "inbound", "payload": "/w=="},
            })
            await socket.send_json({"event": "stop"})
            await asyncio.wait_for(call.media_done.wait(), timeout=5)
    except (ClientError, TimeoutError) as exc:
        raise ControlError("voice_public_media_failed", "The public WebSocket did not carry the fixture audio") from exc
    if call.audio != b"\xff":
        raise ControlError("voice_public_media_failed", "The public WebSocket did not carry the fixture audio")


async def run(call: Call, state: Path, port: int, dial: bool, ask_confirmation_preference: bool,
              question: VoiceQuestion | None = None, *, attempt: str | None = None,
              before_dial=lambda: None, literal_only: bool = False) -> dict:
    runner = web.AppRunner(call.application(), access_log=None, shutdown_timeout=2)
    await runner.setup()
    try:
        try:
            await web.TCPSite(runner, "0.0.0.0", port).start()
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                raise ControlError("voice_port_busy", f"Another process is listening on port {port}") from exc
            raise
        async def reject_redirect(*_):
            raise ControlError("voice_redirect_rejected", "Voice endpoint redirected")

        trace = TraceConfig()
        trace.on_request_redirect.append(reject_redirect)
        async with ClientSession(timeout=ClientTimeout(total=15), trace_configs=[trace]) as client:
            probe_headers = {ROUTE_HEADER: call.route_check}
            async with client.get(call.settings.webhook, headers=probe_headers, allow_redirects=False) as response:
                if response.status != 204 or response.headers.get(ROUTE_HEADER) != call.route_check:
                    raise ControlError("voice_route_unverified", "The configured HTTPS URL did not reach this receiver")
            async with client.post(call.settings.webhook, data=b"{}", allow_redirects=False) as response:
                if response.status != 403:
                    raise ControlError("voice_route_unverified", "The HTTPS receiver did not reject an unsigned callback")
            try:
                async with client.ws_connect(call.stream_url, headers=probe_headers):
                    pass
            except WSServerHandshakeError as exc:
                if exc.status != 403 or exc.headers.get(ROUTE_HEADER) != call.route_check:
                    raise ControlError("voice_stream_route_unverified", "The HTTPS route did not reach the media WebSocket") from exc
            else:
                raise ControlError("voice_stream_route_unverified", "The media route accepted an unsigned upgrade")
            report = {"https_receiver_verified": True, "dial_requested": False}
            if not dial:
                await verify_public_media(client, call)
                return {**report, "public_media_verified": True}
            telnyx, deepgram = await asyncio.gather(
                asyncio.to_thread(gateway, "telnyx"), asyncio.to_thread(gateway, "deepgram"),
            )
            prompt = CONFIRMATION_PROMPT if ask_confirmation_preference else PROMPT
            call.prompt = make_prompt_wav(await post(
                client, deepgram + "/v1/speak?model=aura-2-thalia-en&encoding=linear16&sample_rate=8000&container=none",
                MAX_PROMPT_PCM_BYTES, operation="Deepgram prompt synthesis",
                json={"text": question.prompt if question else prompt},
            ))
            if question is not None and (state / "answer.json").exists():
                raise ControlError("voice_confirmation_pending", "Review the saved voice answer before another call")
            marker = "dial-attempted" if attempt is None else f"dial-attempted-{attempt}"
            try:
                with (state / marker).open("x") as lock:
                    lock.write("Dial requested\n")
            except FileExistsError as exc:
                raise ControlError("voice_already_attempted", "This test has already attempted a dial") from exc
            before_dial()
            call.dial_started = True
            try:
                raw = await post(client, telnyx + "/v2/calls", 65536, operation="Telnyx dial",
                                 json={**call.dial_request(), "command_id": str(uuid4())})
            except ProviderRateLimit:
                raise
            except ControlError as exc:
                return {**report, "dial_requested": True, "dial_error": str(exc), "stream_outcome": call.stream_outcome}
            result = json.loads(raw)["data"]
            call.call_control_id = result["call_control_id"]
            call.call_known.set()
            early_hangup = call.events.execute(
                "SELECT 1 FROM events WHERE call_id = ? AND event_type = 'call.hangup'", (call.call_control_id,)
            ).fetchone()
            if not early_hangup:
                try:
                    await asyncio.wait_for(call.hung_up.wait(), timeout=55)
                except TimeoutError:
                    pass
            if call.connected:
                try:
                    await asyncio.wait_for(call.media_done.wait(), timeout=4)
                except TimeoutError:
                    pass
            event_types = [row[0] for row in call.events.execute(
                "SELECT DISTINCT event_type FROM events WHERE call_id = ? ORDER BY event_type", (call.call_control_id,)
            )]
            report.update(dial_requested=True, signed_events=event_types, prompt_fetched=call.fetched_prompt,
                          audio_seconds=round(len(call.audio) / RATE, 2), stream_outcome=call.stream_outcome)
            if call.offered_media_format is not None:
                report["media_format"] = call.offered_media_format
            report.update(call.hangup_details.get(call.call_control_id, {}))
            if call.call_control_id in call.stream_failures:
                report["stream_failure"] = call.stream_failures[call.call_control_id]
            report["answered_and_hung_up"] = (
                call.fetched_prompt and {"call.answered", "call.hangup"} <= set(event_types)
            )
            if not call.audio or not call.transcription_encoding or "call.answered" not in event_types:
                return {**report, "sip_exchange_verified": False}
            query = urlencode({"model": "nova-3", "encoding": call.transcription_encoding, "sample_rate": RATE, "channels": 1})
            result = json.loads(await post(client, deepgram + "/v1/listen?" + query, 65536,
                                           operation="Deepgram transcription", data=bytes(call.audio),
                                           headers={"Content-Type": f"audio/{call.transcription_encoding}"}))
            transcript = result["results"]["channels"][0]["alternatives"][0]["transcript"]
            words = re.findall(r"[a-z]+", transcript.lower())
            options = ("text", "call") if ask_confirmation_preference else ("blue", "green")
            if question:
                try:
                    choice = await asyncio.to_thread(question.recognize, transcript, literal_only=literal_only)
                except RuntimeFailure as exc:
                    report["interpretation_error"] = exc.kind
                    choice = None
            else:
                choice = words[0] if len(words) == 1 and words[0] in options else None
            return {**report, "recognized_choice": choice, "sip_exchange_verified":
                    bool(choice and call.fetched_prompt and "call.hangup" in event_types)}
    finally:
        await runner.cleanup()


def run_receiver(settings: Settings, state: Path, port: int, dial: bool, ask_confirmation_preference: bool,
                 question: VoiceQuestion | None, *, attempt: str | None = None, before_dial=lambda: None,
                 literal_only: bool = False) -> dict:
    webhook = TelnyxWebhook(settings.public_key)
    state.mkdir(mode=0o700, exist_ok=True)
    directory = state.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or directory.st_mode & 0o077:
        raise ControlError("voice_state_not_private", "Voice state must be an owner-only directory")
    with closing(sqlite3.connect(state / "events.sqlite3")) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, call_id TEXT NOT NULL,
                   event_type TEXT NOT NULL, occurred_at TEXT NOT NULL)""")
        report = asyncio.run(run(Call(settings, webhook, db), state, port, dial, ask_confirmation_preference,
                                 question, attempt=attempt, before_dial=before_dial, literal_only=literal_only))
    if question and report.get("sip_exchange_verified"):
        question.receipt(state, report["recognized_choice"])
        report.update(clarification_id=question.clarification_id, job_id=question.job_id,
                      worker_session=question.session_id, confirmation_pending=True)
    if question and report.get("answered_and_hung_up"):
        (state / "answered-and-hung-up").touch(mode=0o600)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=default_config_path().with_name("voice.toml"))
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, help="Override the configured receiver port")
    parser.add_argument("--verify-speech", action="store_true", help="Check Deepgram with a synthetic phrase")
    parser.add_argument("--dial", action="store_true", help="Place one explicitly approved SIP test call")
    parser.add_argument("--ask-confirmation-preference", action="store_true")
    parser.add_argument("--clarification")
    parser.add_argument("--attempt", help="Use a new named dial attempt for a pending clarification")
    parser.add_argument("--agent-config", type=Path, default=default_config_path())
    args = parser.parse_args()
    if args.clarification and (not args.dial or args.ask_confirmation_preference):
        parser.error("A voice clarification requires one approved dial")
    if args.attempt is not None and (not args.clarification or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", args.attempt)):
        parser.error("A named attempt requires a clarification and a lowercase alphanumeric label with optional hyphens")
    os.umask(0o077)
    try:
        settings = Settings.load(args.config)
        question = (read_question(Config.load(args.agent_config).socket_path, args.clarification)
                    if args.clarification else None)
        report = run_receiver(settings, args.state, args.port if args.port is not None else settings.receiver_port,
                              args.dial, args.ask_confirmation_preference,
                              question, attempt=args.attempt)
        if args.verify_speech:
            asyncio.run(verify_speech())
            report["deepgram_verified"] = True
    except ControlError as exc:
        print(json.dumps({"error": exc.code, "detail": str(exc)}))
        return 1
    except (ConfigError, OSError, sqlite3.Error, ClientError, ValueError, KeyError, TypeError, AttributeError, IndexError, TimeoutError) as exc:
        print(json.dumps({"error": "voice_test_failed", "kind": type(exc).__name__}))
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report.get("sip_exchange_verified") or not args.dial else 1


if __name__ == "__main__":
    raise SystemExit(main())
