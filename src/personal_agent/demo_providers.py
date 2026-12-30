"""Provider adapters for the browser's proposal-only agent."""

import http.client
import json
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from .adapters.codex import CodexRuntime, RuntimeFailure
from .commands import run_command
from .git import Git
from .github import GitHub, Issue, Repository, decode_json, repo_route, validate_pull
from .models import ControlError
from .sprite_connectors import GATEWAY_HOST, gateway_prefix


AUDIO_LIMIT = 2 * 1024 * 1024
AUDIO_TYPES = frozenset(("audio/webm", "audio/ogg", "audio/mp4", "audio/wav"))


class DemoCodex(CodexRuntime):
    def environment(self) -> dict[str, str]:
        env = super().environment()
        for name in ("PERSONAL_AGENT_DEMO_TOKEN", "DEEPGRAM_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
            env.pop(name, None)
        return env

    def generate(self, instructions: str, context: dict, field: str, limit: int) -> str:
        schema = {
            "type": "object",
            "properties": {field: {"type": "string"}},
            "required": [field],
            "additionalProperties": False,
        }
        with tempfile.TemporaryDirectory(prefix="personal-agent-demo-turn-") as directory:
            workdir = Path(directory)
            schema_file = workdir / "output.json"
            schema_file.write_text(json.dumps(schema), encoding="utf-8")
            result = self.start(
                "manager", instructions + "\n\n" + json.dumps(context, ensure_ascii=False), workdir,
                sandbox="read-only", schema=schema_file, ephemeral=True,
            )
        try:
            payload = json.loads(result.message)
            value = payload[field].strip()
            if set(payload) == {field} and 0 < len(value) <= limit and "\x00" not in value:
                value.encode("utf-8")
                return value
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
            pass
        raise RuntimeFailure("invalid_output", "The demo agent returned an invalid response")


class Deepgram:
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key
        self.prefix = None

    def post(self, route: str, data: bytes, content_type: str, limit: int) -> bytes:
        headers = {"Content-Type": content_type}
        if self.api_key:
            connection = http.client.HTTPSConnection("api.deepgram.com", timeout=18)
            headers["Authorization"] = f"Token {self.api_key}"
        else:
            if self.prefix is None:
                result = run_command(["sprite-env", "connectors", "find", "deepgram"], timeout=10)
                try:
                    discovery = json.loads(result.stdout)
                    if result.exit_code or discovery["match"] != "connected":
                        raise ValueError("connector not ready")
                    self.prefix = gateway_prefix(discovery["connector"]["gateway_base_url"], "deepgram")
                except (ValueError, KeyError, TypeError, RecursionError) as exc:
                    raise ControlError("demo_voice", "Deepgram is unavailable") from exc
            connection = http.client.HTTPConnection(GATEWAY_HOST, timeout=18)
            route = self.prefix + route
        try:
            connection.request("POST", route, body=data, headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                raise ControlError("demo_voice", f"Deepgram returned HTTP {response.status}")
            output = response.read(limit + 1)
            if not output or len(output) > limit:
                raise ControlError("demo_voice", "Deepgram returned empty or oversized data")
            return output
        except (OSError, http.client.HTTPException) as exc:
            raise ControlError("demo_voice", "Deepgram could not be reached") from exc
        finally:
            connection.close()

    def speak(self, question: str) -> bytes:
        return self.post(
            "/v1/speak?model=aura-2-thalia-en&encoding=mp3",
            json.dumps({"text": question}).encode(), "application/json", AUDIO_LIMIT,
        )

    def transcribe(self, data: bytes, content_type: str) -> str:
        query = urlencode({"model": "nova-3", "smart_format": "true"})
        raw = self.post(f"/v1/listen?{query}", data, content_type, 256 * 1024)
        try:
            transcript = json.loads(raw)["results"]["channels"][0]["alternatives"][0]["transcript"].strip()
            transcript.encode("utf-8")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as exc:
            raise ControlError("demo_voice", "Deepgram returned an unreadable transcript") from exc
        if len(transcript) > 2000 or "\x00" in transcript:
            raise ControlError("demo_voice", "The recorded reply exceeded the transcript limit")
        return transcript


class LocalGitHub(GitHub):
    """Use a laptop's authenticated GitHub CLI for the same repository operations."""

    def __init__(self):
        pass

    def request(self, method: str, route: str, body: dict | None = None) -> object:
        args = ["gh", "api", "--hostname", "github.com", "--method", method, route]
        if body is None:
            result = run_command(args)
        else:
            with tempfile.NamedTemporaryFile() as payload:
                payload.write(json.dumps(body).encode())
                payload.flush()
                result = run_command([*args, "--input", payload.name])
        if result.exit_code:
            raise ControlError("demo_github", "GitHub CLI could not complete the request")
        return decode_json(result.stdout)


def empty_proposal_commit(git: Git, repository: Repository, branch: str, message: str, path: Path) -> str:
    git.run(path, "init", "--bare", "--quiet")
    git.run(path, "remote", "add", "origin", git.url)
    existing = git.branch_sha(path, branch)
    ref = f"refs/heads/{branch}"
    source = ref if existing else f"refs/heads/{repository.default_branch}"
    git.run(path, "check-ref-format", source)
    git.run(path, "fetch", "--no-tags", "--no-recurse-submodules", "--depth=2",
            "origin", source, timeout=90)
    tip = git.text(path, "rev-parse", "--verify", "FETCH_HEAD")
    if existing:
        sha, parent = tip, git.text(path, "rev-parse", "--verify", f"{tip}^")
    else:
        parent = tip
        tree = git.text(path, "rev-parse", "--verify", f"{parent}^{{tree}}")
        sha = git.text(
            path, "-c", "user.name=Personal Agent", "-c", "user.email=personal-agent@users.noreply.github.com",
            "commit-tree", "--no-gpg-sign", tree, "-p", parent, "-m", message,
        )
    if (
        existing not in (None, sha)
        or git.text(path, "rev-list", "--parents", "-n", "1", sha) != f"{sha} {parent}"
        or git.text(path, "show", "-s", "--format=%B", sha) != message
        or git.text(path, "rev-parse", f"{sha}^{{tree}}") != git.text(path, "rev-parse", f"{parent}^{{tree}}")
    ):
        raise ControlError("demo_branch_mismatch", "The proposal branch must contain one empty commit")
    if existing is None:
        git.run(path, "push", "--no-follow-tags", "--recurse-submodules=no", f"--force-with-lease={ref}:",
                "origin", f"{sha}:{ref}", timeout=90)
    if git.branch_sha(path, branch) != sha:
        raise ControlError("demo_branch_mismatch", "GitHub did not receive the verified proposal branch")
    return sha


def publish_proposal(github: GitHub, git: Git, repository: Repository, issue: Issue,
                     identifier: str, proposal: str) -> str:
    branch = f"personal-agent/demo-{identifier}"
    if branch == repository.default_branch:
        raise ControlError("demo_branch_mismatch", "The proposal requires a separate branch")
    with tempfile.TemporaryDirectory(prefix="personal-agent-demo-pr-") as directory:
        sha = empty_proposal_commit(git, repository, branch, f"Record proposal for issue #{issue.number} ({identifier})",
                                    Path(directory))
    # Keep model-generated text inert in GitHub, including mentions and closing keywords.
    plain = proposal.translate(str.maketrans({"@": "＠", "#": "＃", "<": "‹", ">": "›", "`": "ʼ"}))
    sections = [" ".join(paragraph.split()) for paragraph in plain.split("\n\n") if paragraph.strip()]
    description = (
        f"Related to #{issue.number}\n\n## Proposed approach\n\n"
        + "\n\n".join(sections)
        + "\n\n_Proposal only. No files were changed._"
    )
    route = repo_route(repository.name) + "/pulls"
    existing = github.find_pull_request(repository, branch, sha)
    if existing:
        number = int(existing.rsplit("/", 1)[-1])
    else:
        try:
            created = github.object_request("POST", route, {
                "title": f"Proposal for #{issue.number}: {' '.join(issue.title.split())}"[:240],
                "body": description, "head": branch, "base": repository.default_branch,
            })
            number = created.get("number")
        except ControlError:
            existing = github.find_pull_request(repository, branch, sha)
            if not existing:
                raise
            number = int(existing.rsplit("/", 1)[-1])
    if type(number) is not int or number <= 0:
        raise ControlError("demo_github", "GitHub did not return a pull request number")
    data = github.object_request("GET", f"{route}/{number}")
    if data.get("changed_files") != 0:
        raise ControlError("demo_github", "GitHub did not verify a pull request with zero changed files")
    return validate_pull(data, repository, branch, sha)
