import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_agent.adapters.claude import ClaudeRuntime
from personal_agent.adapters.codex import RuntimeFailure
from personal_agent.db import Store
from personal_agent.models import ControlError


SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"
OTHER = "01931c15-1289-7ad0-8c30-895213d70fee"
FIXTURE = """
import json
import os
import sys

args = sys.argv[1:]
mode = os.environ.get('CLAUDE_FIXTURE_MODE')
if args == ['--version']:
    print('2.1.357 (Claude Code)')
elif args == ['auth', 'status']:
    print(json.dumps({'loggedIn': mode != 'signed-out', 'email': 'private@example.test'}))
elif args == ['--help']:
    print('--restricted --permission-prompts --permission-mode --strict-mcp-config --mcp-config '
          '--print --output-format --verbose --tools --resume --json-schema')
else:
    assert '--restricted' in args and '--strict-mcp-config' in args
    assert args[args.index('--permission-prompts') + 1] == 'none'
    assert '--dangerously-skip-permissions' not in args
    assert args[args.index('--output-format') + 1] == 'stream-json'
    assert 'Bash' not in args[args.index('--tools') + 1]
    assert 'private-fixture' not in args
    prompt = sys.stdin.read()
    resume = '--resume' in args
    if resume:
        assert args[args.index('--resume') + 1] == 'SESSION_ID'
        assert args[args.index('--permission-mode') + 1] == 'acceptEdits'
    else:
        assert args[args.index('--tools') + 1] == ''
        assert prompt.startswith('Role: manager')
    session = 'OTHER_ID' if mode == 'wrong-session' else 'SESSION_ID'
    print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': session}), flush=True)
    if mode == 'rate-limit':
        print(json.dumps({'type': 'result', 'subtype': 'error_during_execution', 'is_error': True,
                          'session_id': session, 'errors': ['You hit your limit: private-fixture']}))
        sys.exit(1)
    print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'session_id': session,
                      'structured_output': {'choice': 'detailed' if resume else None}, 'usage': {'input_tokens': 13}}))
""".replace("SESSION_ID", SESSION).replace("OTHER_ID", OTHER)


class ClaudeAdapterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        executable = self.root / "claude-fixture"
        executable.write_text(f"#!{sys.executable}\n" + FIXTURE)
        executable.chmod(0o700)
        self.runtime = ClaudeRuntime(str(executable), timeout=3)
        self.schema = self.root / "schema.json"
        self.schema.write_text("{}")

    def test_cli_start_and_exact_resume_with_structured_output(self):
        events = []
        first = self.runtime.start("manager", "private-fixture", self.root, schema=self.schema, emit=events.append)
        resumed = self.runtime.resume(first.session_id, "private-fixture", self.root, sandbox="workspace-write",
                                      schema=self.schema, emit=events.append)
        self.assertEqual(first.session_id, resumed.session_id)
        self.assertEqual(json.loads(first.message), {"choice": None})
        self.assertEqual(json.loads(resumed.message), {"choice": "detailed"})
        self.assertEqual(resumed.usage, {"input_tokens": 13})
        self.assertEqual([event.kind for event in events], ["run_started", "session_started"] * 2)

    def test_fails_closed_for_session_mismatch_and_rate_limit(self):
        for mode, code in [("wrong-session", "session_mismatch"), ("rate-limit", "limit_reached")]:
            with self.subTest(mode=mode), patch.dict(os.environ, {"CLAUDE_FIXTURE_MODE": mode}):
                with self.assertRaises(RuntimeFailure) as failure:
                    self.runtime.resume(SESSION, "private-fixture", self.root, sandbox="workspace-write")
                self.assertEqual(failure.exception.kind, code)
                self.assertNotIn("private-fixture", str(failure.exception))
        with patch.dict(os.environ, {"CLAUDE_FIXTURE_MODE": "signed-out"}):
            self.assertEqual(self.runtime.check_available().failure, "auth_required")

    def test_a_claude_profile_cannot_reuse_codex_state(self):
        store = Store(self.root / "state.sqlite3")
        store.migrate()
        store.bind_runtime("codex")
        store.bind_runtime("codex")
        with self.assertRaisesRegex(ControlError, "different coding CLI"):
            store.bind_runtime("claude")
