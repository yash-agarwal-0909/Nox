import http.client
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from .commands import run_command
from .config import valid_repository
from .git import SHA
from .models import ControlError
from .sprite_connectors import GATEWAY_HOST, gateway_prefix


MAX_RESPONSE = 1024 * 1024


@dataclass(frozen=True, slots=True)
class Repository:
    name: str
    default_branch: str


@dataclass(frozen=True, slots=True)
class Issue:
    number: int
    title: str
    body: str


class GatewayError(ControlError):
    def __init__(self, status: int):
        super().__init__("github_gateway_error", f"GitHub connector returned HTTP {status}")
        self.status = status


class GitHub:
    """GitHub REST operations through the current Sprite's connector."""

    def __init__(self, gateway: str):
        try:
            self.prefix = gateway_prefix(gateway, "github")
        except ValueError as exc:
            raise ControlError("invalid_gateway", "GitHub discovery did not return a Sprite-internal HTTP gateway") from exc

    @classmethod
    def discover(cls) -> "GitHub":
        result = run_command(["sprite-env", "connectors", "find", "github"], timeout=15)
        if result.exit_code:
            raise ControlError("github_discovery_failed", "The Sprite could not discover the GitHub connector")
        payload = decode_json(result.stdout)
        connector = payload.get("connector") if isinstance(payload, dict) else None
        if not isinstance(connector, dict) or payload.get("match") != "connected":
            raise ControlError("github_connector_unavailable", "GitHub connector access is required on this Sprite")
        return cls(connector.get("gateway_base_url"))

    def request(self, method: str, route: str, body: dict | None = None) -> object:
        payload = json.dumps(body).encode("ascii") if body is not None else None
        headers = {"Accept": "application/vnd.github+json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        attempts = 3 if method == "GET" else 1
        for attempt in range(attempts):
            connection = http.client.HTTPConnection(GATEWAY_HOST, timeout=8)
            retry_after = None
            try:
                connection.request(method, self.prefix + route, body=payload, headers=headers)
                response = connection.getresponse()
                if response.status == (201 if method == "POST" else 200):
                    return decode_json(response.read(MAX_RESPONSE + 1))
                error = GatewayError(response.status)
                transient = response.status in (429, 500, 502, 503, 504)
                retry_after = response.getheader("Retry-After")
            except (OSError, http.client.HTTPException):
                error = ControlError("github_transport_error", "Could not complete the GitHub connector request")
                transient = True
            finally:
                connection.close()
            if not transient or attempt + 1 == attempts:
                raise error
            delay = 0.25 * (2 ** attempt)
            if retry_after:
                if not retry_after.isdecimal() or len(retry_after) > 2 or int(retry_after) > 2:
                    raise error
                delay = max(delay, int(retry_after))
            time.sleep(delay)
        raise AssertionError("GitHub retry loop must return or raise")

    def repository(self, name: str) -> Repository:
        data = self.object_request("GET", repo_route(name))
        identity, base = data.get("full_name"), data.get("default_branch")
        if not isinstance(identity, str) or identity.lower() != name.lower():
            raise ControlError("repository_mismatch", "GitHub returned a different repository identity")
        if data.get("archived") is True or data.get("disabled") is True or not isinstance(base, str) or not base:
            raise ControlError("repository_unavailable", "Repository is archived, disabled, or has no default branch")
        return Repository(identity, base)

    def issue(self, repository: Repository, number: int) -> Issue:
        if type(number) is not int or number <= 0:
            raise ControlError("invalid_issue", "Expected a positive GitHub issue number")
        data = self.object_request("GET", f"{repo_route(repository.name)}/issues/{number}")
        title, body = data.get("title"), data.get("body")
        if (
            data.get("number") != number or data.get("state") != "open" or "pull_request" in data
            or not isinstance(title, str) or not title.strip() or len(title) > 256
            or not isinstance(body, (str, type(None))) or len(body or "") > 16000
        ):
            raise ControlError("issue_unavailable", "GitHub did not return the expected open issue with a supported payload")
        return Issue(number, title, body or "")

    def object_request(self, method: str, route: str, body: dict | None = None) -> dict:
        result = self.request(method, route, body)
        if not isinstance(result, dict):
            raise ControlError("invalid_github_response", "Expected an object from the GitHub connector")
        return result

    def pull_request(self, repository: Repository, issue: Issue, branch: str, sha: str, body: str) -> str:
        existing = self.find_pull_request(repository, branch, sha)
        if existing:
            return existing
        route = f"{repo_route(repository.name)}/pulls"
        try:
            created = self.object_request("POST", route, {
                "title": f"Fix #{issue.number}: {issue.title}"[:240], "body": body,
                "head": branch, "base": repository.default_branch,
            })
        except ControlError:
            existing = self.find_pull_request(repository, branch, sha)
            if existing:
                return existing
            raise
        number = created.get("number")
        if type(number) is not int or number <= 0:
            raise ControlError("invalid_github_response", "GitHub did not return a pull request number")
        return validate_pull(self.object_request("GET", f"{route}/{number}"), repository, branch, sha)

    def find_pull_request(self, repository: Repository, branch: str, sha: str) -> str | None:
        query = urlencode({"head": f"{repository.name.split('/')[0]}:{branch}", "state": "all"})
        candidates = self.request("GET", f"{repo_route(repository.name)}/pulls?{query}")
        if not isinstance(candidates, list) or len(candidates) > 1:
            raise ControlError("invalid_github_response", "Could not establish a unique existing pull request")
        if candidates:
            return validate_pull(candidates[0], repository, branch, sha)
        return None

    def prerequisite_available(self, repository: Repository, job: dict, base_tip: str) -> bool:
        prefix = f"https://github.com/{repository.name}/pull/"
        url = job.get("pr_url")
        if not isinstance(url, str) or not url.startswith(prefix):
            raise ControlError("pull_mismatch", "Prerequisite has no pull request in the approved repository")
        number = url.removeprefix(prefix)
        if not re.fullmatch(r"[1-9][0-9]{0,18}", number) or SHA.fullmatch(base_tip) is None:
            raise ControlError("pull_mismatch", "Prerequisite pull request or intended base was invalid")
        data = self.object_request("GET", f"{repo_route(repository.name)}/pulls/{number}")
        if data.get("merged") is not True:
            return False
        confirmed = validate_pull(data, repository, job["branch"], job["head_sha"], state="closed")
        merge_commit = data.get("merge_commit_sha")
        if confirmed != url or not isinstance(merge_commit, str) or SHA.fullmatch(merge_commit) is None:
            raise ControlError("pull_mismatch", "GitHub did not confirm the prerequisite's merge commit")
        comparison = self.object_request("GET", f"{repo_route(repository.name)}/compare/{merge_commit}...{base_tip}?per_page=1")
        merge_base = comparison.get("merge_base_commit")
        return (comparison.get("status") in ("ahead", "identical")
                and isinstance(merge_base, dict) and merge_base.get("sha") == merge_commit)


def decode_json(data: bytes) -> object:
    if len(data) > MAX_RESPONSE:
        raise ControlError("invalid_github_response", "GitHub response exceeds its size limit")
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ControlError("invalid_github_response", "GitHub returned invalid JSON") from exc


def repo_route(repository: str) -> str:
    if not valid_repository(repository):
        raise ControlError("invalid_repository", "Expected a GitHub OWNER/REPO")
    return f"/repos/{repository}"


def validate_pull(data: object, repository: Repository, branch: str, sha: str, *, state: str = "open") -> str:
    if not isinstance(data, dict):
        raise ControlError("invalid_github_response", "Expected a pull request object")
    for key, ref in (("head", branch), ("base", repository.default_branch)):
        endpoint = data.get(key)
        repo = endpoint.get("repo") if isinstance(endpoint, dict) else None
        name = repo.get("full_name") if isinstance(repo, dict) else None
        if not isinstance(name, str) or name.lower() != repository.name.lower() or endpoint.get("ref") != ref:
            raise ControlError("pull_mismatch", "Pull request branch or repository did not match the approved target")
        if key == "head" and endpoint.get("sha") != sha:
            raise ControlError("pull_mismatch", "Pull request does not contain the verified commit")
    number = data.get("number")
    canonical = f"https://github.com/{repository.name}/pull/{number}"
    if type(number) is not int or number <= 0 or data.get("html_url") != canonical or data.get("state") != state:
        raise ControlError("pull_mismatch", "GitHub did not return a verified pull request in the expected state")
    return canonical
