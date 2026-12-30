import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .commands import run_command
from .config import valid_repository
from .models import IDENTIFIER, ControlError


SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class Git:
    def __init__(self, url: str, transport: str):
        self.url = url
        self.settings = ["-c", "core.hooksPath=/dev/null"]
        if transport == "https-gh":
            self.settings.extend(["-c", "credential.helper=", "-c", "credential.https://github.com.helper=!gh auth git-credential"])

    @classmethod
    def github(cls, repository: str, transport: str) -> "Git":
        if not valid_repository(repository) or transport not in {"https", "https-gh", "ssh"}:
            raise ControlError("invalid_git_target", "Invalid native Git repository or transport")
        url = f"git@github.com:{repository}.git" if transport == "ssh" else f"https://github.com/{repository}.git"
        return cls(url, transport)

    def run(self, cwd: Path, *args: str, timeout: int = 30) -> bytes:
        env = os.environ.copy()
        # Use the explicit working directory and repository, even from a nested Git shell.
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_NAMESPACE"):
            env.pop(name, None)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes")
        if args[0] == "commit":
            env["GIT_COMMITTER_NAME"] = "Personal Agent"
            env["GIT_COMMITTER_EMAIL"] = "personal-agent@users.noreply.github.com"
        result = run_command(["git", *self.settings, "--literal-pathspecs", *args], cwd=cwd, env=env, timeout=timeout)
        if result.exit_code:
            raise ControlError("git_failed", f"Git {args[0]} exited with status {result.exit_code}")
        return result.stdout

    def text(self, cwd: Path, *args: str) -> str:
        try:
            return self.run(cwd, *args).decode("utf-8").rstrip("\n")
        except UnicodeError as exc:
            raise ControlError("invalid_git_output", "Git returned a name outside the supported UTF-8 encoding") from exc

    def branch_sha(self, cwd: Path, branch: str, *, configured: bool = True) -> str | None:
        ref = f"refs/heads/{branch}"
        self.run(cwd, "check-ref-format", ref)
        if configured:
            self.verify_remote(cwd)
        elif self.text(cwd, "ls-remote", "--get-url", self.url) != self.url:
            raise ControlError("git_remote_mismatch", "Git rewrote the approved remote URL")
        result = self.text(cwd, "ls-remote", "--refs", "origin" if configured else self.url, ref)
        if not result:
            return None
        sha, _, returned_ref = result.partition("\t")
        if returned_ref != ref or SHA.fullmatch(sha) is None:
            raise ControlError("git_ref_mismatch", "Remote Git returned an unexpected branch reference")
        return sha

    def verify_remote(self, cwd: Path) -> None:
        for flags in ((), ("--push",)):
            if self.text(cwd, "remote", "get-url", "--all", *flags, "origin") != self.url:
                raise ControlError("git_remote_mismatch", "The effective Git remote differs from the approved repository")


@dataclass(frozen=True, slots=True)
class Workspace:
    git: Git
    path: Path
    branch: str
    base: str

    @classmethod
    def for_job(cls, git: Git, state_dir: Path, job_id: str, issue: int, base: str) -> "Workspace":
        if not IDENTIFIER.fullmatch(job_id) or type(issue) is not int or issue <= 0:
            raise ControlError("invalid_job", "Invalid job identifier or issue number")
        branch = f"personal-agent/issue-{issue}-{job_id}"
        if branch == base:
            raise ControlError("git_base_mismatch", "The worker branch must differ from the default branch")
        return cls(git, state_dir / "jobs" / job_id / "worktree", branch, base)

    def create(self) -> str:
        root = self.path.parent
        root.mkdir(mode=0o700, parents=True)
        self.git.run(root, "check-ref-format", f"refs/heads/{self.base}")
        if self.git.text(root, "ls-remote", "--get-url", self.git.url) != self.git.url:
            raise ControlError("git_remote_mismatch", "Git rewrote the approved clone URL")
        source = root / "source"
        self.git.run(root, "clone", "--no-checkout", "--no-tags", "--single-branch", "--depth", "1",
                     "--branch", self.base, "--", self.git.url, str(source), timeout=90)
        self.git.verify_remote(source)
        base_ref = f"refs/remotes/origin/{self.base}"
        start = self.git.text(source, "rev-parse", "--verify", base_ref)
        self.git.run(source, "worktree", "add", "-b", self.branch, str(self.path), start)
        self.verify_head(start)
        return start

    def verify_head(self, expected: str) -> None:
        self.git.verify_remote(self.path)
        if (
            self.git.text(self.path, "rev-parse", "--show-toplevel") != str(self.path.resolve())
            or self.git.text(self.path, "symbolic-ref", "HEAD") != f"refs/heads/{self.branch}"
            or self.git.text(self.path, "rev-parse", "--verify", "HEAD") != expected
        ):
            raise ControlError("git_head_mismatch", "Worktree, branch or commit differs from the verified checkout")

    def commit(self, base_sha: str, allowed: tuple[PurePosixPath, ...], issue: int) -> str:
        self.verify_head(base_sha)
        changed = self.git.text(self.path, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", "HEAD", "--")
        untracked = self.git.text(self.path, "ls-files", "--others", "--exclude-standard", "-z")
        paths = sorted(set(filter(None, (*changed.split("\0"), *untracked.split("\0")))))
        if not paths:
            raise ControlError("no_changes", "The worker produced no committable changes")
        for name in paths:
            path = PurePosixPath(name)
            if not any(path == scope or scope in path.parents for scope in allowed):
                raise ControlError("outside_approved_scope", "Worker changed files outside the approved paths")
            if (self.path / name).is_symlink():
                raise ControlError("unsupported_change", "Worker changes may not add or modify symbolic links")
        self.git.run(self.path, "add", "--", *paths)
        self.git.run(
            self.path, "commit", "--no-gpg-sign", "--author=Personal Agent <personal-agent@users.noreply.github.com>",
            "-m", f"Implement issue #{issue}",
        )
        result = self.git.text(self.path, "rev-parse", "--verify", "HEAD")
        if result == base_sha:
            raise ControlError("no_changes", "Worker did not produce a new commit")
        return result

    def verify_clean(self, sha: str) -> None:
        self.verify_head(sha)
        if self.git.run(self.path, "status", "--porcelain", "-z", "--untracked-files=all"):
            raise ControlError("test_changed_worktree", "The checked-out worktree differs from the verified commit")

    def push(self, sha: str) -> None:
        self.verify_clean(sha)
        existing = self.git.branch_sha(self.path, self.branch)
        if existing is None:
            ref = f"refs/heads/{self.branch}"
            # An empty expected value permits creation only, preserving a concurrently created ref.
            self.git.run(self.path, "push", "--no-follow-tags", "--recurse-submodules=no",
                         f"--force-with-lease={ref}:", "origin", f"{sha}:{ref}", timeout=90)
        if self.git.branch_sha(self.path, self.branch) != sha:
            raise ControlError("git_push_mismatch", "Remote branch does not contain the verified commit")
