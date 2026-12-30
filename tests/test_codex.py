import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_agent.adapters.codex import CodexRuntime, RuntimeFailure, classify_error, parse_events
from personal_agent.codex_smoke import run_smoke, verify_detail


MANAGER = "01931c15-1288-7ad0-8c30-895213d70fee"
WORKER = "01931c15-1289-7ad0-8c30-895213d70fee"
FIXTURE = '''
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

args = sys.argv[1:]
assert all(name not in os.environ for name in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'CODEX_ACCESS_TOKEN'))
mode = os.environ.get('FIXTURE_MODE', '')
if args == ['--version']:
    print('codex-cli 0.159.2')
elif args == ['login', 'status']:
    if mode == 'auth':
        print('Not logged in', file=sys.stderr)
        sys.exit(1)
    print('Logged in using ChatGPT', file=sys.stderr)
elif args[-1] == '--help':
    print('--json --skip-git-repo-check')
    if mode == 'voice':
        print('--ephemeral --ignore-user-config')
    if args != ['exec', 'resume', '--help'] or mode != 'no_resume_schema':
        print('--output-schema')
else:
    assert args[:4] == ['--sandbox', 'read-only', '--ask-for-approval', 'never']
    assert args[-1] == '-' and '--json' in args and '--last' not in args
    assert ('--ephemeral' in args) == (mode == 'voice')
    if mode == 'voice':
        assert '--ignore-user-config' in args and 'features.shell_tool=false' in args and 'mcp_servers={}' in args
    assert 'model_provider="openai"' in args
    prompt = sys.stdin.read()
    assert 'fixture-secret-value' not in args
    resume = args[5] == 'resume'
    identifier = args[-2] if resume else ('MANAGER_ID' if prompt.startswith('Role: manager') else 'WORKER_ID')
    if mode == 'wrong_session':
        identifier = 'WORKER_ID'
    print(json.dumps({'type': 'thread.started', 'thread_id': identifier}), flush=True)
    if mode == 'hang':
        time.sleep(20)
    if mode == 'cancel':
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(20)
    if mode == 'limited':
        print(json.dumps({'type': 'turn.failed', 'error': {'message': 'usage limit: fixture-secret-value'}}))
        sys.exit(1)
    if mode == 'incomplete':
        sys.exit(0)
    if mode == 'malformed':
        print('unstructured fixture-secret-value')
        sys.exit(0)
    if mode == 'oversized':
        print('x' * 300_000)
        sys.exit(0)
    if resume:
        detail = Path(identifier).read_text()
    elif mode == 'voice':
        detail = prompt.splitlines()[-1]
    else:
        probe = re.search(r'for a later turn: ([a-z]+-[0-9a-f]+)\\.', prompt)
        detail = probe[1] if probe else prompt.splitlines()[-1]
        Path(identifier).write_text(detail)
    text = json.dumps({'detail': detail})
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}}))
    print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 4, 'output_tokens': 3, 'unknown': 15}}))
'''.replace("MANAGER_ID", MANAGER).replace("WORKER_ID", WORKER)


class CodexTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="pa-codex-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        executable = self.root / "codex-fixture"
        executable.write_text(f"#!{sys.executable}\n" + textwrap.dedent(FIXTURE), encoding="utf-8")
        executable.chmod(0o700)
        self.runtime = CodexRuntime(str(executable), timeout=3)
        self.schema = self.root / "schema.json"
        self.schema.write_text("{}", encoding="utf-8")

    def test_voice_turn_is_ephemeral_and_requires_cli_support(self):
        with patch.dict(os.environ, {"FIXTURE_MODE": "voice"}):
            turn = self.runtime.start("voice classifier", "Keep it concise.", self.root,
                                      schema=self.schema, ephemeral=True)
        self.assertEqual(json.loads(turn.message)["detail"], "Keep it concise.")
        self.assertFalse((self.root / WORKER).exists())

        self.runtime._help.clear()
        with self.assertRaisesRegex(RuntimeFailure, "ephemeral turn"):
            self.runtime.start("voice classifier", "Keep it concise.", self.root, ephemeral=True)

    def test_start_and_exact_resume_with_streamed_identity_and_usage(self):
        events = []
        with patch.dict(os.environ, {"OPENAI_API_KEY": "private", "CODEX_API_KEY": "private", "CODEX_ACCESS_TOKEN": "private"}):
            status = self.runtime.check_available()
            self.assertEqual((status.available, status.auth, status.version), (True, "chatgpt", "0.159.2"))
            first = self.runtime.start("manager", "fixture-secret-value", self.root, schema=self.schema, emit=events.append)
            second = self.runtime.start("worker", "different", self.root)
            continued = self.runtime.resume(first.session_id, "Recall the original detail", self.root,
                                            schema=self.schema, emit=events.append)
        self.assertEqual((first.session_id, second.session_id, continued.session_id), (MANAGER, WORKER, MANAGER))
        self.assertEqual(verify_detail(continued, "fixture-secret-value")["usage"], {"input_tokens": 4, "output_tokens": 3})
        self.assertTrue(continued.schema_enforced)
        self.assertEqual([event.kind for event in events], ["run_started", "session_started"] * 2)
        self.assertEqual(events[1].session_id, MANAGER)
        self.assertNotEqual(events[0].run_id, events[2].run_id)

    def test_resume_can_validate_output_when_cli_has_no_schema_flag(self):
        start = self.runtime.start("manager", "remember me", self.root, schema=self.schema)
        with patch.dict(os.environ, {"FIXTURE_MODE": "no_resume_schema"}):
            resumed = self.runtime.resume(start.session_id, "Recall", self.root, schema=self.schema)
        self.assertFalse(resumed.schema_enforced)
        verify_detail(resumed, "remember me")
        with self.assertRaisesRegex(RuntimeFailure, "different detail"):
            verify_detail(resumed, "different")

    def test_bad_turns_fail_safely_and_keep_session_id_when_known(self):
        modes = {"malformed": "invalid_output", "incomplete": "invalid_output", "oversized": "invalid_output",
                 "limited": "limit_reached", "auth": "auth_required"}
        for mode, failure in modes.items():
            with self.subTest(mode=mode), patch.dict(os.environ, {"FIXTURE_MODE": mode}):
                with self.assertRaises(RuntimeFailure) as error:
                    self.runtime.start("manager", "fixture", self.root)
                self.assertEqual(error.exception.kind, failure)
                self.assertEqual(error.exception.session_id, None if mode == "auth" else MANAGER)
                self.assertNotIn("fixture-secret-value", str(error.exception))

    def test_resume_rejects_invalid_or_mismatched_identity(self):
        with self.assertRaisesRegex(RuntimeFailure, "UUID"):
            self.runtime.resume("--last", "Continue", self.root)
        with patch.dict(os.environ, {"FIXTURE_MODE": "wrong_session"}), self.assertRaises(RuntimeFailure) as error:
            self.runtime.resume(MANAGER, "Continue", self.root)
        self.assertEqual(error.exception.kind, "session_mismatch")
        self.assertEqual(error.exception.session_id, MANAGER)

    def test_timeout_and_cancel_cleanup(self):
        self.runtime.timeout = 0.3
        with patch.dict(os.environ, {"FIXTURE_MODE": "hang"}), self.assertRaises(RuntimeFailure) as error:
            self.runtime.start("manager", "wait", self.root)
        self.assertEqual(error.exception.kind, "timeout")
        self.assertEqual(error.exception.session_id, MANAGER)
        self.assertFalse(self.runtime.cancel(error.exception.run_id))

        self.runtime.timeout = 5

        def cancel_after_session(event):
            if event.kind == "session_started":
                self.assertTrue(self.runtime.cancel(event.run_id))

        started = time.monotonic()
        with patch.dict(os.environ, {"FIXTURE_MODE": "cancel"}), self.assertRaises(RuntimeFailure) as error:
            self.runtime.start("manager", "wait", self.root, emit=cancel_after_session)
        self.assertEqual(error.exception.kind, "canceled")
        self.assertEqual(error.exception.session_id, MANAGER)
        self.assertLess(time.monotonic() - started, 5)

    def test_error_categories_and_event_validation(self):
        samples = {
            "request failed with 401 Unauthorized": "auth_required",
            "approval denied by policy": "tool_denied",
            "stream disconnected unexpectedly": "retryable_failure",
            "unexpected CLI termination": "permanent_failure",
        }
        for message, expected in samples.items():
            self.assertEqual(classify_error(message), expected)
        with self.assertRaisesRegex(RuntimeFailure, "invalid event envelope"):
            list(parse_events([json.dumps({"message": "private"}).encode()]))

    def test_three_turn_probe_uses_exact_session_and_records_identity_events(self):
        with patch("personal_agent.codex_smoke.CodexRuntime", return_value=self.runtime):
            evidence = run_smoke(self.root, timeout=3)
        self.assertTrue(evidence["exact_session_resume"])
        self.assertNotEqual(evidence["manager"]["detail"], evidence["worker"]["detail"])
        self.assertEqual(evidence["manager"]["detail"], evidence["resumed_manager"]["detail"])
        lines = (self.root / "probe-events.jsonl").read_text(encoding="utf-8").splitlines()
        sessions = [event["session_id"] for event in map(json.loads, lines) if event["kind"] == "session_started"]
        self.assertEqual(sessions, [MANAGER, WORKER, MANAGER])
