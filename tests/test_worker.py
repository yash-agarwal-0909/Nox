import json
import subprocess
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from personal_agent.adapters.codex import RuntimeEvent, RuntimeFailure, TurnResult
from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI
from personal_agent.commands import run_command
from personal_agent.config import Config
from personal_agent.db import MIGRATIONS, Store
from personal_agent.git import Git
from personal_agent.github import GitHub, Issue, Repository, validate_pull
from personal_agent.github_smoke import DEMO_BODY, DEMO_MARKER, DEMO_TITLE, demo_issue
from personal_agent.models import ControlError, DelegationRequest
from personal_agent.retention import clean_worktree
from personal_agent.voice_clarification import VoiceQuestion, VoiceReceipt
from personal_agent.worker import run_job, validate_paths


REPO = "Owner/Fixture"
SESSION = "01931c15-1288-7ad0-8c30-895213d70fee"


def git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.DEVNULL, text=True).strip()


class GitHubTests(unittest.TestCase):
    def setUp(self):
        self.github = GitHub("http://sprite.internal/v1/gateway/github/conn_fixture")
        self.repository = Repository(REPO, "trunk")
        self.sha = "a" * 40
        self.branch = "personal-agent/issue-1-test"
        self.pull = {
            "number": 42, "state": "open", "html_url": f"https://github.com/{REPO}/pull/42",
            "head": {"repo": {"full_name": REPO}, "ref": self.branch, "sha": self.sha},
            "base": {"repo": {"full_name": REPO}, "ref": "trunk"},
        }

    def test_rejects_wrong_gateway_and_issue_scope(self):
        with self.assertRaises(ControlError):
            GitHub("http://unrelated.example/v1/gateway/github/conn_fixture")
        with patch.object(self.github, "request", return_value={
            "number": 1, "title": "Fixture", "state": "open", "pull_request": {},
        }), self.assertRaisesRegex(ControlError, "open issue"):
            self.github.issue(self.repository, 1)
        with patch.object(self.github, "request", return_value={"full_name": "Other/Repo", "default_branch": "main"}), \
             self.assertRaisesRegex(ControlError, "different repository"):
            self.github.repository(REPO)

    def test_connector_posts_once_and_checks_created_pr(self):
        with patch.object(self.github, "request", side_effect=[[], {"number": 42}, self.pull]) as request:
            result = self.github.pull_request(self.repository, Issue(1, "Fixture", ""), self.branch, self.sha, "Closes #1")
        self.assertEqual(result, self.pull["html_url"])
        self.assertEqual([call.args[0] for call in request.call_args_list], ["GET", "POST", "GET"])
        self.assertEqual(request.call_args_list[1].args[2]["head"], self.branch)

    def test_connector_reconciles_uncertain_create_once_and_rejects_wrong_head(self):
        with patch.object(self.github, "request", side_effect=[[], ControlError("transport", "uncertain"), [self.pull]]) as request:
            result = self.github.pull_request(self.repository, Issue(1, "Fixture", ""), self.branch, self.sha, "Closes #1")
        self.assertEqual(result, self.pull["html_url"])
        self.assertEqual([call.args[0] for call in request.call_args_list], ["GET", "POST", "GET"])
        with self.assertRaisesRegex(ControlError, "verified commit"):
            validate_pull(self.pull, self.repository, self.branch, "b" * 40)

    def test_approved_demo_issue_is_reused_without_posting(self):
        data = {"number": 3, "title": DEMO_TITLE, "body": DEMO_BODY + "\n" + DEMO_MARKER}
        with patch.object(self.github, "request", return_value=[data]) as request:
            self.assertEqual(demo_issue(self.github, self.repository), 3)
        self.assertEqual([call.args[0] for call in request.call_args_list], ["GET"])
        with patch.object(self.github, "request", return_value=[{**data, "title": "Changed"}]), \
             self.assertRaisesRegex(ControlError, "differs from the approved fixture"):
            demo_issue(self.github, self.repository)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="pa-worker-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.remote = self.root / "origin.git"
        self.seed = self.root / "seed"
        self.seed.mkdir()
        git(self.root, "init", "--bare", "--initial-branch=trunk", str(self.remote))
        git(self.seed, "init", "--initial-branch=trunk")
        (self.seed / "README.md").write_text("Fixture\n")
        git(self.seed, "add", "README.md")
        git(self.seed, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-m", "Seed trunk")
        self.base = git(self.seed, "rev-parse", "HEAD")
        git(self.seed, "push", str(self.remote), "HEAD:refs/heads/trunk")

        state = self.root / "state"
        state.mkdir(mode=0o700)
        self.config = Config(state, "codex")
        self.store = Store(state / "state.sqlite3")
        self.store.migrate()
        self.job = self.store.submit(DelegationRequest(REPO, (1,), "Fixture", "test"))["delegation"]["jobs"][0]
        self.github = Mock(spec=GitHub)
        self.github.repository.return_value = Repository(REPO, "trunk")
        self.github.issue.return_value = Issue(1, "Add fixture", "Add a simple module")
        self.github.pull_request.return_value = f"https://github.com/{REPO}/pull/42"
        self.tests = ["python3", "-B", "-c", "import demo; assert demo.VALUE == 42"]

    def agent(self, filename="demo.py", content="VALUE = 42\n"):
        runtime = Mock()

        def start(_role, _prompt, cwd, **options):
            options["emit"](RuntimeEvent("session_started", "demo-run", SESSION))
            self.assertEqual(self.store.job(self.job["id"])["session_id"], SESSION)
            (cwd / filename).write_text(content)
            return TurnResult("demo-run", SESSION, json.dumps({"status": "completed", "summary": "Fixture"}), {}, True)

        runtime.start.side_effect = start
        return runtime

    def test_verified_job_uses_isolated_git_branch_and_publishes_once(self):
        runtime = self.agent()
        first = self.execute(runtime)
        self.assertEqual(first["status"], "pr_created")
        self.assertEqual(first["head_sha"], git(self.remote, "rev-parse", f"refs/heads/{first['branch']}"))
        self.assertEqual(git(self.remote, "rev-parse", "refs/heads/trunk"), self.base)
        self.assertEqual(self.execute(runtime), first)
        self.assertEqual(runtime.start.call_count, 1)
        self.github.pull_request.assert_called_once()
        body = self.github.pull_request.call_args.args[-1]
        self.assertIn("## Changed files\n\n- <code>demo.py</code>", body)
        self.assertIn(f"## Verification\n\nIndependent verification passed for commit `{first['head_sha']}`.", body)
        self.assertNotIn(json.dumps(self.tests), body)
        self.assertNotIn(self.tests[-1], body)

    def test_out_of_scope_edits_do_not_push(self):
        with self.assertRaisesRegex(ControlError, "approved paths"):
            self.execute(self.agent("other.py"))
        result = self.store.job(self.job["id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["last_error"], "outside_approved_scope")
        self.github.pull_request.assert_not_called()
        self.assertEqual(git(self.remote, "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/trunk")

    def test_retention_removes_only_clean_worktree_for_reverified_pr(self):
        job = self.execute(self.agent())
        path = Path(job["worktree"])
        self.github.find_pull_request.return_value = job["pr_url"]
        with patch.object(Git, "github", return_value=Git(str(self.remote), "https")), \
             patch.object(GitHub, "discover", return_value=self.github):
            (path / "local.txt").write_text("Unpublished work\n")
            with self.assertRaises(ControlError):
                clean_worktree(self.config, self.store, job["id"])
            (path / "local.txt").unlink()
            self.assertTrue(clean_worktree(self.config, self.store, job["id"])["removed"])
            self.assertFalse(clean_worktree(self.config, self.store, job["id"])["removed"])
        self.assertFalse(path.exists())
        self.assertEqual(self.store.job(job["id"])["pr_url"], job["pr_url"])
        self.assertEqual(git(self.remote, "rev-parse", f"refs/heads/{job['branch']}"), job["head_sha"])

    def test_pause_at_turn_boundary_preserves_uncommitted_work_and_resumes_same_session(self):
        runtime = self.agent()
        start = runtime.start.side_effect

        def pause_after_edit(*args, **kwargs):
            result = start(*args, **kwargs)
            self.store.control_job(self.job["id"], "pause", "Review the edit")
            return result

        runtime.start.side_effect = pause_after_edit
        paused = self.execute(runtime)
        self.assertEqual(paused["status"], "paused")
        path = Path(paused["worktree"])
        self.assertTrue((path / "demo.py").exists())
        self.assertEqual(git(path, "rev-parse", "HEAD"), self.base)
        self.github.pull_request.assert_not_called()
        self.store.control_job(self.job["id"], "resume", "Continue with approved scope")
        runtime.resume.return_value = TurnResult("next-run", SESSION, json.dumps({"status": "completed", "summary": "Fixture"}), {}, True)
        self.assertEqual(self.execute(runtime)["status"], "pr_created")
        self.assertEqual(runtime.resume.call_args.args[0], SESSION)
        runtime.start.assert_called_once()

    def test_automatic_timeout_retries_the_exact_persisted_session(self):
        self.config = replace(self.config, automatic=True)
        runtime = self.agent()
        start = runtime.start.side_effect

        def timeout_after_edit(*args, **kwargs):
            start(*args, **kwargs)
            raise RuntimeFailure("timeout", "Fixture timeout")

        runtime.start.side_effect = timeout_after_edit
        queued = self.execute(runtime)
        self.assertEqual((queued["status"], queued["retry_count"]), ("queued", 1))
        self.assertEqual(self.store.pending_automatic(), [])
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE jobs SET retry_at = 0 WHERE id = ?", (self.job["id"],))
        runtime.resume.return_value = TurnResult("next-run", SESSION, json.dumps({"status": "completed", "summary": "Fixture"}), {}, True)
        self.assertEqual(self.execute(runtime)["status"], "pr_created")
        self.assertEqual(runtime.resume.call_args.args[0], SESSION)
        runtime.start.assert_called_once()

    def test_failed_test_blocks_push_and_keeps_worktree(self):
        with self.assertRaisesRegex(ControlError, "verification"):
            self.execute(self.agent(content="VALUE = 99\n"))
        result = self.store.job(self.job["id"])
        self.assertEqual(result["last_error"], "verification_failed")
        self.assertTrue((Path(result["worktree"]) / "demo.py").is_file())
        self.github.pull_request.assert_not_called()
        self.assertEqual(git(self.remote, "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/trunk")

    def test_retry_after_push_does_not_rerun_worker(self):
        self.github.pull_request.side_effect = [ControlError("github_transport_error", "Unavailable"),
                                                f"https://github.com/{REPO}/pull/42"]
        runtime = self.agent()
        with self.assertRaises(ControlError):
            self.execute(runtime)
        self.assertEqual(self.store.job(self.job["id"])["status"], "ready_for_pr")
        self.assertEqual(self.execute(runtime)["status"], "pr_created")
        runtime.start.assert_called_once()

    def test_migration_preserves_an_existing_queued_phase1_job(self):
        legacy = Store(self.root / "legacy.sqlite3")
        with patch("personal_agent.db.MIGRATIONS", MIGRATIONS[:1]):
            legacy.migrate()
        with closing(legacy.connect()) as db, db:
            db.execute("INSERT INTO delegations VALUES (?, ?, ?, ?, ?, ?)",
                       ("delegation", "key", REPO, "", "queued", "2026-01-01T00:00:00+00:00"))
            db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?)", ("job", "delegation", 1, 0, "queued"))
        legacy.migrate()
        self.assertEqual(legacy.job("job")["status"], "queued")
        self.assertIsNone(legacy.job("job")["session_id"])

    def test_confirmed_answer_resumes_original_worker_and_verifies_its_choice(self):
        runtime = Mock()
        self.tests = ["python3", "-B", "-c", "import demo, sys; assert demo.VALUE == int(sys.argv[1])", "{confirmed_choice}"]

        def block(_role, _prompt, cwd, **options):
            options["emit"](RuntimeEvent("session_started", "start-run", SESSION))
            (cwd / "demo.py").write_text("# Existing unfinished work\n")
            outcome = {"status": "needs_clarification", "summary": "Developer must choose", "clarification": {
                "question": "Which value should be used?", "context": "Two approved values",
                "options": ["42", "99"], "recommendation": "42", "consequence": "Wait for a choice",
            }}
            return TurnResult("start-run", SESSION, json.dumps(outcome), {}, True)

        def continue_worker(identifier, prompt, cwd, **options):
            self.assertEqual(identifier, SESSION)
            self.assertIn('confirmed choice "99"', prompt)
            self.assertEqual(str(cwd), blocked["worktree"])
            self.assertEqual((cwd / "demo.py").read_text(), "# Existing unfinished work\n")
            options["emit"](RuntimeEvent("session_started", "resume-run", SESSION))
            (cwd / "demo.py").write_text("VALUE = 99\n")
            return TurnResult("resume-run", SESSION, '{"status":"completed","summary":"Applied the choice","clarification":null}', {}, True)

        runtime.start.side_effect = block
        runtime.resume.side_effect = continue_worker
        blocked = self.execute(runtime)
        self.assertEqual(blocked["status"], "awaiting_clarification")
        self.github.pull_request.assert_not_called()
        clarification = self.store.latest_question(blocked["id"])
        self.assertEqual(clarification["status"], "pending_review")
        self.store.expose_question(clarification["id"], "Choose the desired value.")
        api = ControlAPI(self.config, self.store, FakeRuntime())
        payload = {"op": "answer", "clarification_id": clarification["id"], "job_id": blocked["id"],
                   "session_id": SESSION, "choice": "99", "confirmed": True}
        for wrong, code in (({"session_id": "0" * 36}, "clarification_scope_mismatch"),
                            ({"choice": "I am not sure"}, "unrecognized_answer"),
                            ({"confirmed": False}, "invalid_answer_request")):
            with self.assertRaises(ControlError) as error:
                api.dispatch({**payload, **wrong})
            self.assertEqual(error.exception.code, code)
        voice = VoiceQuestion(clarification["id"], blocked["id"], SESSION, "Choose the desired value.", ("42", "99"))
        voice.receipt(self.root, voice.recognize("Option two."))
        with patch("personal_agent.voice_clarification.request", side_effect=lambda _socket, data: api.dispatch(data)):
            receipt = VoiceReceipt.load(self.root / "answer.json")
            self.assertTrue(receipt.confirm(self.config.socket_path, clarification["id"], "99")["accepted"])
        self.assertFalse(api.dispatch(payload)["accepted"])
        with self.assertRaisesRegex(ControlError, "different confirmed answer"):
            api.dispatch({**payload, "choice": "42"})
        with self.assertRaisesRegex(ControlError, "verified human answer"):
            self.execute(runtime)
        self.store.manager_confirm_answer(clarification["id"], "99")
        result = self.execute(runtime)
        self.assertEqual(result["status"], "pr_created")
        self.assertEqual(result["resume_run_id"], "resume-run")
        self.assertEqual(json.loads(result["tests"])[-1], "99")
        self.assertEqual(self.store.question(clarification["id"])["status"], "applied")
        runtime.start.assert_called_once()
        runtime.resume.assert_called_once()

    def execute(self, runtime):
        def run_fixture_test(cwd, command):
            result = run_command(command, cwd=cwd)
            if result.exit_code:
                raise ControlError("verification_failed", "Fixture verification failed")

        return run_job(self.config, self.store, self.job["id"], validate_paths(["demo.py"]), self.tests,
                       connector=lambda: self.github, runtime=runtime,
                       git_factory=lambda _name, _transport: Git(str(self.remote), "https"), tester=run_fixture_test)
