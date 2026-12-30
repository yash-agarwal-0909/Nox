import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from personal_agent.demo import DemoAgent, DemoRuns, WebError, receipt
from personal_agent.demo_providers import Deepgram, publish_proposal
from personal_agent.git import Git
from personal_agent.github import Issue, Repository
from personal_agent.models import ControlError


REPOSITORY = Repository("Owner/Fixture", "main")
ISSUE = Issue(7, "Choose a worker timeout", "The default timeout needs to distinguish local and remote work.")
REQUEST = {
    "request_key": "a" * 32,
    "issue": ISSUE.number,
    "brief": "Explain how to update the timeout.",
    "question_task": "Ask a focused question.",
    "proposal_task": "Use the reply in a prose proposal.",
}


class DemoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.runs = DemoRuns(self.root / "demo.sqlite3", REPOSITORY.name)
        self.github = Mock()
        self.github.repository.return_value = REPOSITORY
        self.github.issue.return_value = ISSUE
        self.voice = Mock(spec=Deepgram)
        self.voice.speak.return_value = b"generated speech"
        self.voice.transcribe.return_value = "Prefer a shorter timeout for local runs."
        self.runtime = Mock()
        self.runtime.generate.side_effect = [
            "Should local runs use a shorter timeout than remote runs?",
            "Use a shorter timeout for local runs and cover both configurations with tests.",
        ]
        self.agent = DemoAgent(self.runs, lambda: self.github, Mock(), self.voice, self.runtime, None)

    def test_requires_generated_audio_and_confirmed_transcript_before_publishing(self):
        request = self.runs.submit(REQUEST)
        identifier = request["id"]
        self.assertEqual(self.runs.submit(REQUEST)["id"], identifier)
        with self.assertRaisesRegex(WebError, "Start a new demo"):
            self.runs.submit({**REQUEST, "brief": "Different brief"})
        with self.assertRaisesRegex(WebError, "Record your reply"):
            self.runs.answer(identifier, {"transcript_id": "unconfirmed"})

        self.agent.step(self.runs.next())
        self.assertEqual(receipt(self.runs.read(identifier))["status"], "voicing")
        with self.assertRaises(WebError):
            self.runs.audio(identifier)
        self.agent.step(self.runs.next())
        self.voice.speak.assert_called_once_with("Should local runs use a shorter timeout than remote runs?")
        self.assertEqual(self.runs.audio(identifier), b"generated speech")
        self.assertIsNone(self.runs.next())

        first = self.agent.transcribe(identifier, b"audio", "audio/webm")
        second = self.agent.transcribe(identifier, b"new audio", "audio/webm")
        with self.assertRaisesRegex(WebError, "current transcript"):
            self.runs.answer(identifier, {"transcript_id": first["transcript_id"]})
        self.assertIsNone(self.runs.next())
        answer = {"transcript_id": second["transcript_id"]}
        self.assertEqual(self.runs.answer(identifier, answer)["status"], "planning")
        self.assertEqual(self.runs.answer(identifier, answer)["status"], "planning")
        self.agent.step(self.runs.next())
        self.assertEqual(self.runtime.generate.call_args.args[0], REQUEST["proposal_task"])
        self.assertEqual(self.runtime.generate.call_args.args[1]["spoken_reply"], second["transcript"])

        with patch("personal_agent.demo.publish_proposal", side_effect=[
            ControlError("demo_github", "Temporary publication failure"),
            f"https://github.com/{REPOSITORY.name}/pull/2",
        ]) as publish:
            with self.assertLogs("personal_agent.demo", level="WARNING"):
                self.agent.step(self.runs.next())
            self.assertIsNone(self.runs.next())
            self.assertTrue(receipt(self.runs.read(identifier))["can_retry"])
            self.runs.retry(identifier)
            self.agent.step(self.runs.next())
            self.assertEqual(publish.call_args_list[0], publish.call_args_list[1])
        self.assertEqual(self.runtime.generate.call_count, 2)
        result = receipt(self.runs.read(identifier))
        self.assertEqual(result["status"], "completed")
        self.assertIn("shorter timeout", result["proposal"])

    def test_silence_does_not_advance_the_run(self):
        identifier = self.runs.submit(REQUEST)["id"]
        self.agent.step(self.runs.next())
        self.agent.step(self.runs.next())
        self.voice.transcribe.return_value = ""
        with self.assertRaisesRegex(WebError, "No speech was detected"):
            self.agent.transcribe(identifier, b"silence", "audio/webm")
        self.assertIsNone(self.runs.next())
        self.assertIsNone(self.runs.read(identifier)["transcript_id"])

    def test_publisher_uses_an_empty_commit_and_verifies_a_single_pull_request(self):
        origin = self.root / "origin.git"
        source = self.root / "source"
        source.mkdir()
        git = Git(str(origin), "https")
        git.run(self.root, "init", "--bare", "--initial-branch=main", str(origin))
        git.run(source, "init", "--initial-branch=main")
        (source / "application.py").write_text("timeout = 30\n")
        git.run(source, "add", "--", "application.py")
        git.run(source, "commit", "--no-gpg-sign", "--author=Personal Agent <personal-agent@users.noreply.github.com>",
                "-m", "Initial project")
        git.run(source, "push", str(origin), "main")
        base = git.text(source, "rev-parse", "HEAD")
        identifier = "c" * 32
        branch = f"personal-agent/demo-{identifier}"
        url = f"https://github.com/{REPOSITORY.name}/pull/4"
        upstream = Mock()
        upstream.find_pull_request.side_effect = [None, url]

        def api(method, route, body=None):
            if method == "POST":
                self.assertEqual(body["head"], branch)
                self.assertIn("Preserve the remote timeout.", body["body"])
                self.assertNotIn("@team", body["body"])
                return {"number": 4}
            self.assertTrue(route.endswith("/pulls/4"))
            head = git.text(origin, "rev-parse", branch)
            self.assertEqual(git.text(origin, "rev-parse", f"{head}^"), base)
            self.assertEqual(git.text(origin, "diff-tree", "--no-commit-id", "--name-only", "-r", head), "")
            return {"number": 4, "html_url": url, "state": "open", "changed_files": 0,
                    "base": {"ref": "main", "repo": {"full_name": REPOSITORY.name}},
                    "head": {"ref": branch, "sha": head, "repo": {"full_name": REPOSITORY.name}}}

        upstream.object_request.side_effect = api
        proposal = "Preserve the remote timeout. @team"
        self.assertEqual(publish_proposal(upstream, git, REPOSITORY, ISSUE, identifier, proposal), url)
        self.assertEqual(publish_proposal(upstream, git, REPOSITORY, ISSUE, identifier, proposal), url)
        self.assertEqual(sum(call.args[0] == "POST" for call in upstream.object_request.call_args_list), 1)
        self.assertEqual(git.text(origin, "rev-parse", "main"), base)


if __name__ == "__main__":
    unittest.main()
