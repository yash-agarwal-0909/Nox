import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI
from personal_agent.config import Config
from personal_agent.db import Store
from personal_agent.web import Inbox, WebError, Workspace, issues_view, public_receipt, repository_url, snapshot, submission


REPO = "Owner/Fixture"
SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"


class WebBridgeTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        root = Path(home.name)
        self.inbox = Inbox(root / "requests.sqlite3")
        self.config = Config(root, "codex", automatic=True)
        self.store = Store(root / "state.sqlite3")
        self.store.migrate()
        self.control = ControlAPI(self.config, self.store, FakeRuntime())
        self.policy = {"1": {"paths": ["demo.py"], "test": ["python3", "-B", "tests.py"], "depends_on": []}}
        self.workspace = Workspace(self.inbox, self.config, REPO, self.policy)

    def test_strict_github_url_and_bounded_submission(self):
        self.assertEqual(repository_url("https://github.com/Owner/Fixture.git"), REPO)
        for unsafe in ("http://github.com/Owner/Fixture", "https://github.com@localhost/Owner/Fixture",
                       "https://github.com:443/Owner/Fixture", "https://github.com/Owner/Fixture/issues/1",
                       "https://github.com/Owner/%2e%2e", "https://github.com/Owner/Repo?x=1"):
            with self.subTest(unsafe=unsafe), self.assertRaises(WebError):
                repository_url(unsafe)
        valid = {"repository": f"https://github.com/{REPO}", "issues": [1], "prompt": "Check the change."}
        self.assertEqual(submission(valid), (REPO, [1], "Check the change."))
        for issues in ([True], [1, 1], [1, 2, 3, 4, 5, 6], [2**53]):
            with self.assertRaises(WebError):
                submission({**valid, "issues": issues})

    def test_public_queue_and_receipt_never_submit_or_expose_private_id(self):
        entry = self.inbox.submit(REPO, [1], "Review the issue.")
        self.assertEqual(entry["status"], "pending")
        self.assertEqual(self.store.delegations(), [])
        self.inbox.review(entry["id"], lambda row: "private-delegation")
        result = public_receipt(Inbox(self.inbox.path).get(entry["id"]))
        self.assertEqual(result["status"], "started")
        self.assertNotIn("private-delegation", str(result))

    def test_owner_review_uses_only_server_policy_and_is_idempotent(self):
        entry = self.inbox.submit(REPO, [1], "Fix the issue.")
        def approve(row):
            return self.workspace.start(row["repository"], row["issues"], row["prompt"], "inbox-" + row["id"])

        with patch.object(self.workspace, "socket", side_effect=self.control.dispatch) as socket:
            result = self.inbox.review(entry["id"], approve)
            self.assertEqual(self.inbox.review(entry["id"], approve), result)
            self.assertEqual(self.inbox.review(entry["id"], None), result)
            socket.assert_called_once()
            self.assertEqual(socket.call_args.args[0]["policy"], self.policy)
            self.assertEqual(socket.call_args.args[0]["contact"], "local")
        self.assertEqual(len(self.store.delegations()), 1)

    def test_rejects_unapproved_issues_and_keeps_the_request_pending(self):
        entry = self.inbox.submit(REPO, [9], "Attempt a different issue.")
        with patch.object(self.workspace, "socket") as socket, self.assertRaisesRegex(WebError, "outside"):
            self.inbox.review(entry["id"], lambda row: self.workspace.start(
                row["repository"], row["issues"], row["prompt"], "inbox-" + row["id"]))
        socket.assert_not_called()
        with patch.object(self.workspace, "socket") as socket, self.assertRaisesRegex(WebError, "approved policy"):
            self.workspace.start("Other/Fixture", [1], "Attempt a different repository.", "other-repo")
        socket.assert_not_called()
        self.assertEqual(self.inbox.get(entry["id"])["status"], "pending")

    def test_report_projects_real_timestamps_and_answers_through_control_api(self):
        with patch.object(self.workspace, "socket", side_effect=self.control.dispatch):
            run = self.workspace.start(REPO.lower(), [1], "Ask first.", "browser-review")
            job = self.store.status(run)["jobs"][0]
            self.store.update_job(job["id"], "queued", "running", session_id=SESSION,
                                  base_sha="a" * 40, worktree="/private/worktree")
            question = {"question": "Which option?", "context": "Fixture", "options": ["Short", "Long"],
                        "recommendation": "Short", "consequence": "The worker waits."}
            self.store.blocker(job["id"], SESSION, question)
            clarity = self.store.latest_question(job["id"])["id"]
            self.store.expose_question(clarity, "Which option?")
            data = snapshot(self.store, run)
            self.assertCountEqual([event["actor"] for event in data["events"]], ["Manager", "Worker", "Supervisor"])
            self.assertEqual(data["questions"][0]["options"], question["options"])
            self.assertNotIn(SESSION, json.dumps(data))
            self.assertNotIn("/private/worktree", json.dumps(data))
            other = self.workspace.start(REPO, [1], "Another run.", "browser-another")
            with self.assertRaisesRegex(WebError, "does not belong"):
                self.workspace.answer(other, clarity, {"choice": "Short", "confirmed": True})
            self.assertTrue(self.workspace.answer(run, clarity, {"choice": "Short", "confirmed": True})["accepted"])
            self.assertEqual(self.store.job(job["id"])["status"], "queued")

    def test_issue_metadata_excludes_pull_requests_and_rebuilds_provider_urls(self):
        data = [{"number": 1, "state": "open", "title": "Fix", "body": "Context", "html_url": "https://bad.test",
                 "labels": [{"name": "bug"}]}, {"number": 2, "state": "open", "title": "PR", "pull_request": {}},
                {"number": 3, "state": "closed", "title": "Closed"}]
        self.assertEqual(issues_view(data, REPO), [
            {"number": 1, "title": "Fix", "body": "Context", "url": f"https://github.com/{REPO}/issues/1",
             "labels": ["bug"], "updated": None, "comments": 0}
        ])
