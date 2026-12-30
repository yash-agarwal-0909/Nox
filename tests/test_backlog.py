import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from personal_agent.adapters.codex import RuntimeEvent, RuntimeFailure, TurnResult
from personal_agent.backlog import Backlog, parse_policy, validate_schedule
from personal_agent.backlog_smoke import fixture_roles
from personal_agent.config import Config
from personal_agent.db import Store
from personal_agent.github import GitHub, Issue, Repository
from personal_agent.models import ControlError, DelegationRequest


REPO = "Owner/Fixture"
MANAGER = "01931c15-1288-7ad0-8c30-895213d70fee"
BASE_SHA = "b" * 40
POLICY = {
    str(number): {"paths": [f"issue_{number}.py"], "test": ["python3", "-B", f"issue_{number}.py"],
                  "depends_on": [1] if number == 3 else []}
    for number in (1, 2, 3)
}
SCHEDULE = {"jobs": [{"issue": 3, "depends_on": [1]}, {"issue": 2, "depends_on": []}, {"issue": 1, "depends_on": []}]}


class PolicyTests(unittest.TestCase):
    def test_policy_keeps_explicit_priority_and_dependencies(self):
        raw = {**POLICY, "1": {**POLICY["1"], "priority": 5}}
        policy = parse_policy(raw, {1, 2, 3})
        self.assertEqual(list(validate_schedule(SCHEDULE, policy)), [1, 3, 2])
        with self.assertRaisesRegex(ControlError, "explicitly approved dependency"):
            validate_schedule({"jobs": [{"issue": number, "depends_on": []} for number in (1, 2, 3)]}, policy)
        self.assertEqual(fixture_roles(raw), ({1, 2}, 3))

    def test_missing_reference_cycles_and_unapproved_jobs_are_rejected(self):
        missing = {**POLICY, "3": {**POLICY["3"], "depends_on": [5]}}
        with self.assertRaisesRegex(ControlError, "distinct approved issue"):
            parse_policy(missing, {1, 2, 3})
        flexible = {key: {"paths": fields["paths"], "test": fields["test"]} for key, fields in POLICY.items()}
        policies = parse_policy(flexible, {1, 2, 3})
        cyclic = {"jobs": [{"issue": 1, "depends_on": [3]}, {"issue": 2, "depends_on": []}, {"issue": 3, "depends_on": [1]}]}
        with self.assertRaisesRegex(ControlError, "cycle"):
            validate_schedule(cyclic, policies)
        with self.assertRaisesRegex(ControlError, "unapproved or repeated"):
            validate_schedule({"jobs": [{"issue": 1, "depends_on": []}] * 3}, policies)


class DependencyTests(unittest.TestCase):
    def test_open_pr_is_not_available_and_merged_commit_requires_ancestry(self):
        github = GitHub("http://sprite.internal/v1/gateway/github/conn_test")
        repo = Repository(REPO, "main")
        job = {"pr_url": f"https://github.com/{REPO}/pull/10", "branch": "feature", "head_sha": "c" * 40}
        with patch.object(github, "object_request", return_value={"merged": False}) as request:
            self.assertFalse(github.prerequisite_available(repo, job, BASE_SHA))
        request.assert_called_once()
        merge_sha = "a" * 40
        merged = {
            "number": 10, "merged": True, "state": "closed", "merge_commit_sha": merge_sha, "html_url": job["pr_url"],
            "head": {"ref": job["branch"], "sha": job["head_sha"], "repo": {"full_name": REPO}},
            "base": {"ref": "main", "repo": {"full_name": REPO}},
        }
        comparison = {"status": "diverged", "merge_base_commit": {"sha": "d" * 40}}
        with patch.object(github, "object_request", side_effect=[merged, comparison]):
            self.assertFalse(github.prerequisite_available(repo, job, BASE_SHA))
        comparison = {"status": "ahead", "merge_base_commit": {"sha": merge_sha}}
        with patch.object(github, "object_request", side_effect=[merged, comparison]):
            self.assertTrue(github.prerequisite_available(repo, job, BASE_SHA))


class BacklogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="pa-backlog-")
        self.addCleanup(temp.cleanup)
        state = Path(temp.name)
        self.store = Store(state / "state.sqlite3")
        self.store.migrate()
        self.config = Config(state, "codex")
        self.delegation = self.store.submit(DelegationRequest(REPO, (1, 2, 3), "Serial", "fixture"))["delegation"]
        self.github = Mock(spec=GitHub)
        self.github.repository.return_value = Repository(REPO, "main")
        self.github.issue.side_effect = lambda repo, n: Issue(n, f"Test issue {n}", "Fixture")
        self.github.prerequisite_available.return_value = False
        self.runtime = Mock()
        self.runtime.start.side_effect = self.schedule
        self.runtime.resume.side_effect = self.schedule
        self.git = Mock()
        self.git.branch_sha.return_value = BASE_SHA
        self.executed = []
        self.scheduler = Backlog(self.config, self.store, self.github, self.runtime,
                                 execute=self.worker, git_factory=lambda _repo, _transport: self.git)

    @staticmethod
    def schedule(*args, **options):
        options["emit"](RuntimeEvent("session_started", "run-fixture", MANAGER))
        return TurnResult("run-fixture", MANAGER, json.dumps(SCHEDULE), {}, True)

    def worker(self, config, store, job_id, paths, command, **options):
        active = store.update_job(job_id, "queued", "running")
        self.assertEqual(sum(job["status"] == "running" for job in store.status(self.delegation["id"])["jobs"]), 1)
        self.executed.append((active["issue_number"], options["required_base"]))
        store.update_job(job_id, "running", "ready_for_pr", session_id=f"worker-{job_id}")
        return store.update_job(job_id, "ready_for_pr", "pr_created", pr_url=f"https://github.com/{REPO}/pull/{active['issue_number'] + 9}")

    def test_serial_backlog_reuses_durable_schedule_and_holds_open_pr(self):
        report = self.scheduler.run(self.delegation["id"], POLICY)
        self.assertEqual(report["execution_order"], [2, 1])
        self.assertEqual(report["manager_session"], MANAGER)
        self.assertEqual(report["delegation"]["status"], "waiting_dependency")
        self.assertEqual([job["status"] for job in report["delegation"]["jobs"]],
                         ["pr_created", "pr_created", "waiting_dependency"])
        self.assertIsNone(report["delegation"]["jobs"][2]["session_id"])

        replay = self.scheduler.run(self.delegation["id"], POLICY)
        self.assertEqual(replay["execution_order"], [])
        self.runtime.start.assert_called_once()
        self.github.prerequisite_available.assert_called_once()
        self.github.prerequisite_available.return_value = True
        resumed = self.scheduler.run(self.delegation["id"], POLICY)
        self.assertEqual(resumed["execution_order"], [3])
        self.assertEqual(self.executed, [(2, None), (1, None), (3, BASE_SHA)])
        self.assertEqual(resumed["delegation"]["status"], "completed")

    def test_reopens_the_exact_manager_session_after_interrupted_plan(self):
        delegation_id = self.delegation["id"]
        self.store.backlog(delegation_id, json.dumps(POLICY, sort_keys=True))
        self.store.record_manager(delegation_id, MANAGER)
        self.scheduler.run(delegation_id, POLICY)
        self.runtime.start.assert_not_called()
        self.assertEqual(self.runtime.resume.call_args.args[0], MANAGER)

    def test_auth_limit_stops_before_next_worker(self):
        def limited(config, store, job_id, *args, **kwargs):
            store.update_job(job_id, "queued", "running")
            store.update_job(job_id, "running", "paused", last_error="limit_reached")
            raise RuntimeFailure("limit_reached", "Fixture usage limit")

        self.scheduler.execute = limited
        report = self.scheduler.run(self.delegation["id"], POLICY)
        self.assertEqual(report["execution_order"], [2])
        self.assertEqual(report["failures"], {2: "limit_reached"})
        self.assertEqual(report["delegation"]["jobs"][0]["status"], "queued")

    def test_interrupted_worker_prevents_duplicate_dispatch(self):
        self.store.update_job(self.delegation["jobs"][0]["id"], "queued", "running")
        with self.assertRaisesRegex(ControlError, "previously running"):
            self.scheduler.run(self.delegation["id"], POLICY)
        self.runtime.start.assert_not_called()
        self.assertEqual(self.executed, [])

    def test_manager_assesses_blocker_and_must_confirm_exact_saved_choice(self):
        job_id = self.delegation["jobs"][0]["id"]
        worker_session = "01931c15-1289-7ad0-8c30-895213d70fee"
        self.store.update_job(job_id, "queued", "running", session_id=worker_session, base_sha=BASE_SHA)
        self.store.blocker(job_id, worker_session, {"question": "Which channel?", "context": "Choose the default",
                           "options": ["email", "in-app"], "recommendation": "email", "consequence": "Work waits"})
        self.runtime.resume.side_effect = [
            TurnResult("review", MANAGER, '{"action":"ask_human","question":"Which channel should be the default?"}', {}, True),
            TurnResult("bad-answer", MANAGER, '{"action":"apply","choice":"email"}', {}, True),
            TurnResult("answer", MANAGER, '{"action":"apply","choice":"in-app"}', {}, True),
        ]
        first = self.scheduler.run(self.delegation["id"], POLICY)
        record = first["clarifications"][0]
        self.assertEqual(record["status"], "awaiting_answer")
        self.assertEqual(record["manager_question"], "Which channel should be the default?")
        self.assertEqual(first["execution_order"], [2])
        self.store.answer(record["id"], job_id, worker_session, "in-app")
        wrong = self.scheduler.run(self.delegation["id"], POLICY)
        self.assertEqual(wrong["failures"], {1: "manager_answer_mismatch"})
        self.assertEqual(self.store.question(record["id"])["manager_confirmed"], 0)

        def apply_choice(config, store, identifier, paths, command, **kwargs):
            self.assertEqual(store.question(record["id"])["manager_confirmed"], 1)
            self.assertEqual(store.job(identifier)["session_id"], worker_session)
            self.store.apply_answer(record["id"], identifier, worker_session)
            return self.worker(config, store, identifier, paths, command, **kwargs)

        self.scheduler.execute = apply_choice
        self.scheduler.run(self.delegation["id"], POLICY)
        self.assertTrue(all(call.args[0] == MANAGER for call in self.runtime.resume.call_args_list))
        self.assertEqual(self.store.question(record["id"])["status"], "applied")
